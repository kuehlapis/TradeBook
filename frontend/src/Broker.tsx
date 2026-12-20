import { useId } from "react";

const COMMON = ["DBS Vickers", "Endowus", "FSMOne", "IBKR", "moomoo", "OCBC Securities", "POEMS", "Saxo", "Syfe", "Tiger Brokers", "UOB Kay Hian", "Webull"];

// Type any name, or pick one used before or a common one.
export function BrokerInput({ value, used, onChange }: { value: string; used: string[]; onChange: (v: string) => void }) {
  const id = useId();
  const others = COMMON.filter((c) => !used.some((u) => u.toLowerCase() === c.toLowerCase()));
  return (
    <>
      <input required maxLength={40} list={id} value={value} placeholder="Tiger Brokers" onChange={(e) => onChange(e.target.value)} />
      <datalist id={id}>{[...used, ...others].map((b) => <option key={b} value={b} />)}</datalist>
    </>
  );
}
