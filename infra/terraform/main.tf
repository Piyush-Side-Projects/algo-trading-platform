# Algo trading backend (NSE cash, INR): FastAPI on Lambda behind a function URL that only answers requests carrying a
# valid Cloudflare Access login, one DynamoDB table for state, Parquet candles on S3, and EventBridge schedules for the
# evening scan, the morning Kite login link and the market-hours fill check. No VPC and no NAT gateway, so no fixed
# hourly costs. Nothing here places or changes orders. Applied by .github/workflows/deploy-aws.yml.

data "aws_caller_identity" "me" {}

locals {
  account_id = data.aws_caller_identity.me.account_id
  ssm_prefix = "/${var.name}/"
  ssm_arn    = "arn:aws:ssm:${var.region}:${local.account_id}:parameter/${var.name}"

  common_env = {
    ALGO_DATA_PROVIDER  = "stored"
    ALGO_STATE_TABLE    = aws_dynamodb_table.state.name
    ALGO_CANDLES_BUCKET = aws_s3_bucket.candles.bucket
    ALGO_UNIVERSE       = var.universe
    ALGO_UNIVERSE_INDEX = var.universe_index
    ALGO_SSM_PREFIX     = local.ssm_prefix
  }

  # Scheduled jobs. Times are IST (the schedules run in Asia/Kolkata).
  jobs = {
    evening = {
      handler     = "app.lambda_handler.evening"
      description = "NSE EOD + Upstox 1h -> analysis and 7-stage model -> Universe / Radar / Opportunity."
      memory      = 2048 # 1 GB ran out once 8 months of Upstox 1h bars loaded for every stock
      timeout     = 900
      schedule    = "cron(30 18 ? * MON-FRI *)" # 6:30 PM, after NSE publishes the bhavcopy (about 6 PM)
      retries     = 1
      writes_s3   = true
    }
    morning = {
      handler     = "app.lambda_handler.morning"
      description = "8:30 AM IST: alert with the link to the day's manual Kite login."
      memory      = 512
      timeout     = 30
      schedule    = "cron(30 8 ? * MON-FRI *)"
      retries     = 0
      writes_s3   = false
    }
    market = {
      handler     = "app.lambda_handler.market"
      description = "Every 5 min in market hours: new Kite fills (journal + check-in alert) and management alerts."
      memory      = 512
      timeout     = 60
      schedule    = "cron(*/5 9-15 ? * MON-FRI *)"
      retries     = 0
      writes_s3   = false
    }
    growth = {
      handler     = "app.lambda_handler.growth"
      description = "Multibagger list: company filings and results every 30 min, and the search for new companies after each results season."
      memory      = 512
      timeout     = 600
      schedule    = "cron(25,55 8-23 ? * * *)" # the announcements file holds the current day only, so the last run is just before midnight
      retries     = 0
      writes_s3   = false
    }
    filings = {
      handler     = "app.lambda_handler.filings"
      description = "Results and shareholding files on NSE: auditor, related-party deals and pledges of the stocks on the lists."
      memory      = 1024 # yearly reports are PDFs of up to 20 MB
      timeout     = 240
      schedule    = "cron(*/5 8-23 ? * * *)" # the feeds name only the last 20 files
      retries     = 0
      writes_s3   = false
    }
    backtest = {
      handler     = "app.lambda_handler.backtest"
      description = "Past calls of every Nifty 500 stock for the Test tab; calls itself for shares of the stocks, several at a time."
      memory      = 1769 # one full vCPU
      timeout     = 900
      schedule    = "cron(0/20 19-21 ? * MON-FRI *)" # after the evening scan; a run with nothing new ends in seconds
      retries     = 0
      writes_s3   = true
    }
  }
}
