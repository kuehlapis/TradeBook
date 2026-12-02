output "url" {
  value = local.use_https ? "https://${var.domain_name}" : "http://${aws_lb.main.dns_name}"
}

output "ecr_repository_url" {
  value = aws_ecr_repository.app.repository_url
}

output "deploy_role_arn" {
  description = "Put this in the GitHub repo variable AWS_DEPLOY_ROLE_ARN"
  value       = aws_iam_role.deploy.arn
}

output "certificate_dns_record" {
  description = "Add this CNAME at your domain registrar so AWS can issue the HTTPS certificate"
  value       = local.use_https ? one(aws_acm_certificate.main[0].domain_validation_options) : null
}

output "alb_dns_name" {
  description = "Point your domain (CNAME) here"
  value       = aws_lb.main.dns_name
}
