output "api_url" {
  description = "Lambda function URL; the Cloudflare Pages Function forwards /api/* here (API_ORIGIN)."
  value       = aws_lambda_function_url.api.function_url
}

output "evening_function" {
  description = "Invoke by hand to run the scan now; payload {\"refresh_universe\": true} re-runs the weekly filters."
  value       = aws_lambda_function.job["evening"].function_name
}

output "candles_bucket" {
  value = aws_s3_bucket.candles.bucket
}

output "state_table" {
  value = aws_dynamodb_table.state.name
}

output "github_deploy_role_arn" {
  description = "Optional: put this in the GitHub secret AWS_ROLE_ARN, then delete the stored AWS keys."
  value       = aws_iam_role.github_deploy.arn
}
