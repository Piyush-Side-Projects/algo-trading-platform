variable "name" {
  description = "Prefix for every resource name. SSM parameters live under /<name>/."
  type        = string
  default     = "algo-trading"
}

variable "region" {
  description = "AWS region (Mumbai, close to NSE and to the user)."
  type        = string
  default     = "ap-south-1"
}

variable "lambda_zip" {
  description = "Path to the Lambda package built by infra/build-lambda.sh."
  type        = string
  default     = "../../build/lambda.zip"
}

variable "access_team_domain" {
  description = "Cloudflare Zero Trust team domain that signs the Access login tokens."
  type        = string
  default     = "piyush-trading.cloudflareaccess.com"
}

variable "access_aud" {
  description = "Audience tag of the Cloudflare Access app protecting the UI (looked up by the deploy workflow)."
  type        = string
}

variable "access_emails" {
  description = "Comma-separated emails allowed to use the API (same list as Cloudflare Access)."
  type        = string
  sensitive   = true
}

variable "universe" {
  description = "Comma-separated NSE symbols for the evening scan instead of the Nifty 200. Leave empty."
  type        = string
  default     = ""
}

variable "universe_index" {
  description = "NSE index whose members the evening job filters: nifty200 or nifty500."
  type        = string
  default     = "nifty500"
  validation {
    condition     = contains(["nifty200", "nifty500"], var.universe_index)
    error_message = "universe_index must be nifty200 or nifty500."
  }
}

variable "log_retention_days" {
  type    = number
  default = 30
}

variable "budget_email" {
  description = "Email for the monthly AWS budget alarm. Empty = no budget alarm."
  type        = string
  default     = ""
  sensitive   = true
}

variable "monthly_budget_usd" {
  type    = number
  default = 2
}

variable "github_repo" {
  description = "owner/name of the repo whose main branch may deploy through the OIDC role."
  type        = string
  default     = "Piyush-Side-Projects/algo-trading-platform"
}

variable "create_github_oidc_provider" {
  description = "false when the account already has the token.actions.githubusercontent.com provider (the workflow checks)."
  type        = bool
  default     = true
}
