// k6 load test. PROFILE picks one: smoke, load, stress or history. See README.md.
import { check, sleep } from "k6";
import http from "k6/http";

const PROFILE = __ENV.PROFILE || "smoke";
const USERS = Number(__ENV.USERS || (PROFILE === "load" ? 200 : 10));
const SITE = (__ENV.SITE || "http://app:8000").replace(/\/+$/, ""); // the Docker copy, or a test copy on Render
const APP = `${SITE}/api`;
const json = { "Content-Type": "application/json" };
const STEPS = [20, 40, 60, 80, 100]; // requests started each second, whether or not earlier ones have finished

const PROFILES = {
  // Does everything work, including one trade sent 50 times at once?
  smoke: {
    scenarios: {
      users: { executor: "constant-vus", vus: USERS, duration: "15s", env: { PAUSE: "1" } },
      duplicates: { executor: "shared-iterations", vus: 1, iterations: 3, exec: "duplicates" },
    },
    thresholds: { checks: ["rate==1"] },
  },
  // Do people using it normally get quick answers?
  load: {
    scenarios: { users: { executor: "constant-vus", vus: USERS, duration: __ENV.DURATION || "60s", env: { PAUSE: "10" } } },
    thresholds: {
      checks: ["rate>0.99"],
      "http_req_duration{name:portfolio}": ["p(95)<500"],
      "http_req_duration{name:log trade}": ["p(95)<500"],
    },
  },
  // Where does it stop keeping up? Nothing here fails the run: read each step's p(95) and dropped_iterations.
  stress: {
    scenarios: Object.fromEntries(STEPS.map((rate, i) => [`at_${rate}_per_second`, {
      executor: "constant-arrival-rate", rate, duration: "12s", startTime: `${i * 14}s`,
      preAllocatedVUs: 100, exec: "page", gracefulStop: "2s",
    }])),
    thresholds: Object.fromEntries(STEPS.flatMap((rate) => [
      [`http_req_duration{scenario:at_${rate}_per_second}`, ["max>=0"]], // makes k6 print the step
      [`http_reqs{scenario:at_${rate}_per_second}`, ["count>=0"]],
      [`dropped_iterations{scenario:at_${rate}_per_second}`, ["count>=0"]],
    ])),
  },
  // How slow is it for someone with 10,000 trades?
  history: {
    scenarios: { heavy: { executor: "shared-iterations", vus: 1, iterations: 15, exec: "heavy" } },
    thresholds: { checks: ["rate==1"], "http_req_duration{name:portfolio}": ["max>=0"], "http_req_duration{name:log trade}": ["max>=0"] },
  },
};
if (!PROFILES[PROFILE]) throw new Error(`PROFILE must be one of: ${Object.keys(PROFILES).join(", ")}`);
if (SITE !== "http://app:8000" && PROFILE === "stress") throw new Error("stress is for the Docker copy only: it is too much for a hosted one");
if (USERS < 1 || USERS > 500) throw new Error("USERS must be 1 to 500: that is how many accounts seed.py makes");

export const options = {
  ...PROFILES[PROFILE],
  cloud: { distribution: { singapore: { loadZone: "amazon:sg:singapore", percent: 100 } } }, // only used by `k6 cloud run`
  setupTimeout: "3m",
  batch: 50, // k6 otherwise sends only 6 at a time to one site
  batchPerHost: 50,
  summaryTrendStats: ["med", "p(95)", "p(99)", "max"],
};

// Only accounts made by seed.py can sign in, so pointing this at the live site by mistake stops here.
// Everyone signs in for real before the clock starts. Password checks are slow on purpose, so they are not in the results.
export function setup() {
  const names = PROFILE === "history" ? ["heavy"] : Array.from({ length: PROFILE === "stress" ? 500 : USERS }, (_, i) => `user${i}`);
  return names.map((name) => {
    const res = http.post(`${APP}/auth/login`, JSON.stringify({ email: `${name}@example.com`, password: __ENV.LOAD_PASSWORD }), { headers: json });
    if (res.status !== 200) throw new Error(`Sign-in failed for ${name}: ${res.status}`);
    http.cookieJar().clear(`${APP}/`);
    return res.cookies.session[0].value;
  });
}

const as = (session, name) => ({ headers: json, cookies: { session }, tags: { name }, timeout: "30s" });

function openPortfolio(session) {
  const res = http.get(`${APP}/portfolio`, as(session, "portfolio"));
  check(res, { "portfolio opened, with positions": (r) => r.status === 200 && r.json("positions.#") > 0 });
}

function newTrade() {
  const ts = new Date(Date.now() - Math.random() * 365 * 86400e3).toISOString(); // a random minute, so it isn't taken for a duplicate
  return JSON.stringify({ symbol: "AAPL", side: "BUY", quantity: "1", price: "100.5", fee: "1", account: "moomoo", ts });
}

function logTrade(session) {
  check(http.post(`${APP}/trades`, newTrade(), as(session, "log trade")), { "trade logged": (r) => r.status === 201 });
}

// Someone using the site: opens their portfolio, sometimes logs a trade, then looks at the page for a while.
export default function (sessions) {
  const session = sessions[(__VU - 1) % sessions.length];
  const pause = Number(__ENV.PAUSE);
  if (__ITER === 0) sleep(Math.random() * pause); // people don't all arrive together
  openPortfolio(session);
  if (Math.random() < 0.1) logTrade(session);
  sleep(pause * (0.8 + Math.random() * 0.4));
}

export function page(sessions) {
  openPortfolio(sessions[Math.floor(Math.random() * sessions.length)]);
}

export function heavy([session]) {
  openPortfolio(session);
  logTrade(session);
}

export function duplicates(sessions) {
  const body = newTrade();
  const all = http.batch(Array.from({ length: 50 }, () => ["POST", `${APP}/trades`, body, as(sessions[0], "same trade")]));
  const count = (status) => all.filter((r) => r.status === status).length;
  check(all, { "same trade sent 50 times: 1 saved, 49 refused": () => count(201) === 1 && count(409) === 49 });
}
