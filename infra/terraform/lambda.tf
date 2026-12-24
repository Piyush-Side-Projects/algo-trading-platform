# ---------- Package ----------
resource "aws_s3_object" "package" {
  bucket      = aws_s3_bucket.artifacts.id
  key         = "lambda/package.zip"
  source      = var.lambda_zip
  source_hash = filemd5(var.lambda_zip)
}

locals {
  code_hash = filebase64sha256(var.lambda_zip)
}

# ---------- Roles ----------
data "aws_iam_policy_document" "lambda_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "api" {
  name               = "${var.name}-api"
  assume_role_policy = data.aws_iam_policy_document.lambda_trust.json
}

resource "aws_iam_role" "jobs" {
  name               = "${var.name}-jobs"
  assume_role_policy = data.aws_iam_policy_document.lambda_trust.json
}

data "aws_iam_policy_document" "shared" {
  statement {
    sid = "State"
    actions = [
      "dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:DeleteItem", "dynamodb:Query",
      "dynamodb:BatchGetItem", "dynamodb:BatchWriteItem", "dynamodb:ConditionCheckItem", "dynamodb:DescribeTable",
    ]
    resources = [aws_dynamodb_table.state.arn]
  }
  statement {
    sid       = "CandlesRead"
    actions   = ["s3:GetObject", "s3:ListBucket"]
    resources = [aws_s3_bucket.candles.arn, "${aws_s3_bucket.candles.arn}/*"]
  }
  statement {
    sid       = "Secrets"
    actions   = ["ssm:GetParameter", "ssm:GetParameters", "ssm:GetParametersByPath"]
    resources = ["${local.ssm_arn}/*"]
  }
  statement {
    sid       = "Logs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["arn:aws:logs:${var.region}:${local.account_id}:log-group:/aws/lambda/${var.name}-*:*"]
  }
}

data "aws_iam_policy_document" "api" {
  source_policy_documents = [data.aws_iam_policy_document.shared.json]
  statement {
    sid       = "PushKey" # the app creates its own web-push key once (SecureString, never overwritten)
    actions   = ["ssm:PutParameter"]
    resources = ["${local.ssm_arn}/push/*"]
  }
}

data "aws_iam_policy_document" "jobs" {
  source_policy_documents = [data.aws_iam_policy_document.shared.json]
  statement {
    sid       = "CandlesWrite"
    actions   = ["s3:PutObject", "s3:DeleteObject"]
    resources = ["${aws_s3_bucket.candles.arn}/*"]
  }
  statement {
    sid       = "BacktestShares" # the backtest job runs its shares of the stocks as Lambdas of its own
    actions   = ["lambda:InvokeFunction"]
    resources = ["arn:aws:lambda:${var.region}:${local.account_id}:function:${var.name}-backtest"]
  }
  statement {
    sid       = "ParallelLimit"
    actions   = ["lambda:GetAccountSettings"]
    resources = ["*"]
  }
}

resource "aws_iam_role_policy" "api" {
  name   = "app"
  role   = aws_iam_role.api.id
  policy = data.aws_iam_policy_document.api.json
}

resource "aws_iam_role_policy" "jobs" {
  name   = "app"
  role   = aws_iam_role.jobs.id
  policy = data.aws_iam_policy_document.jobs.json
}

# ---------- Log groups (created first so retention applies) ----------
resource "aws_cloudwatch_log_group" "fn" {
  for_each          = toset(concat(["api"], keys(local.jobs)))
  name              = "/aws/lambda/${var.name}-${each.key}"
  retention_in_days = var.log_retention_days
}

# ---------- API ----------
resource "aws_lambda_function" "api" {
  function_name     = "${var.name}-api"
  description       = "FastAPI app; every request must carry a valid Cloudflare Access login (app/cloud/auth.py)."
  role              = aws_iam_role.api.arn
  runtime           = "python3.13"
  architectures     = ["x86_64"]
  handler           = "app.lambda_handler.api"
  memory_size       = 1024 # the Test tab holds 3 years of 500 stocks in memory
  timeout           = 30
  s3_bucket         = aws_s3_object.package.bucket
  s3_key            = aws_s3_object.package.key
  s3_object_version = aws_s3_object.package.version_id
  source_code_hash  = local.code_hash

  environment {
    variables = merge(local.common_env, {
      ALGO_REQUIRE_AUTH       = "true"
      ALGO_ACCESS_TEAM_DOMAIN = var.access_team_domain
      ALGO_ACCESS_AUD         = var.access_aud
      ALGO_ACCESS_EMAILS      = var.access_emails
    })
  }

  logging_config {
    log_format = "Text"
    log_group  = aws_cloudwatch_log_group.fn["api"].name
  }

  depends_on = [aws_iam_role_policy.api]
}

# Reachable over HTTPS, but the app refuses anything without a Cloudflare Access login token (401), and fails closed
# (503) if the Access settings are missing. The UI's Pages Function forwards /api/* here.
resource "aws_lambda_function_url" "api" {
  function_name      = aws_lambda_function.api.function_name
  authorization_type = "NONE"
  invoke_mode        = "BUFFERED"
}

# Since October 2025 a public function URL needs both permissions; the second is limited to calls via the URL.
resource "aws_lambda_permission" "url" {
  statement_id           = "FunctionUrlPublic"
  action                 = "lambda:InvokeFunctionUrl"
  function_name          = aws_lambda_function.api.function_name
  principal              = "*"
  function_url_auth_type = "NONE"
}

resource "aws_lambda_permission" "url_invoke" {
  statement_id             = "FunctionUrlInvoke"
  action                   = "lambda:InvokeFunction"
  function_name            = aws_lambda_function.api.function_name
  principal                = "*"
  invoked_via_function_url = true
}

# ---------- Scheduled jobs ----------
resource "aws_lambda_function" "job" {
  for_each          = local.jobs
  function_name     = "${var.name}-${each.key}"
  description       = each.value.description
  role              = aws_iam_role.jobs.arn
  runtime           = "python3.13"
  architectures     = ["x86_64"]
  handler           = each.value.handler
  memory_size       = each.value.memory
  timeout           = each.value.timeout
  s3_bucket         = aws_s3_object.package.bucket
  s3_key            = aws_s3_object.package.key
  s3_object_version = aws_s3_object.package.version_id
  source_code_hash  = local.code_hash

  environment {
    variables = local.common_env
  }

  logging_config {
    log_format = "Text"
    log_group  = aws_cloudwatch_log_group.fn[each.key].name
  }

  depends_on = [aws_iam_role_policy.jobs]
}

data "aws_iam_policy_document" "scheduler_trust" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["scheduler.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account_id]
    }
  }
}

resource "aws_iam_role" "scheduler" {
  name               = "${var.name}-scheduler"
  assume_role_policy = data.aws_iam_policy_document.scheduler_trust.json
}

resource "aws_iam_role_policy" "scheduler" {
  name = "invoke-jobs"
  role = aws_iam_role.scheduler.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = "lambda:InvokeFunction"
      Resource = [for f in aws_lambda_function.job : f.arn]
    }]
  })
}

resource "aws_scheduler_schedule" "job" {
  for_each                     = local.jobs
  name                         = "${var.name}-${each.key}"
  description                  = each.value.description
  schedule_expression          = each.value.schedule
  schedule_expression_timezone = "Asia/Kolkata"

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = aws_lambda_function.job[each.key].arn
    role_arn = aws_iam_role.scheduler.arn
    retry_policy {
      maximum_retry_attempts = each.value.retries
    }
  }
}
