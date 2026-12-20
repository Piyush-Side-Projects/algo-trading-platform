terraform {
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }

  # State lives in a private, versioned S3 bucket that the deploy workflow creates on its first run
  # (algo-trading-tfstate-<account id>). The bucket, key and region are passed by `terraform init -backend-config`.
  # use_lockfile = S3-native locking, so no DynamoDB lock table is needed.
  backend "s3" {
    use_lockfile = true
    encrypt      = true
  }
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      project    = var.name
      managed-by = "terraform"
    }
  }
}
