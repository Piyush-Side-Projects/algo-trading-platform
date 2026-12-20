# Optional upgrade from stored AWS keys: a role that only this repo's main branch can assume with GitHub's OIDC token.
# After the first deploy, put the output github_deploy_role_arn in the GitHub secret AWS_ROLE_ARN and delete the
# AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY secrets (and the IAM user's keys); the workflow prefers the role.

resource "aws_iam_openid_connect_provider" "github" {
  count          = var.create_github_oidc_provider ? 1 : 0
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

locals {
  github_oidc_arn = "arn:aws:iam::${local.account_id}:oidc-provider/token.actions.githubusercontent.com"
  own             = "arn:aws:%s:${var.region}:${local.account_id}:%s"
}

data "aws_iam_policy_document" "github_trust" {
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [local.github_oidc_arn]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = ["repo:${var.github_repo}:ref:refs/heads/main"]
    }
  }
}

resource "aws_iam_role" "github_deploy" {
  name                 = "${var.name}-github-deploy"
  assume_role_policy   = data.aws_iam_policy_document.github_trust.json
  max_session_duration = 3600
  depends_on           = [aws_iam_openid_connect_provider.github]
}

# What Terraform needs to manage this stack, limited to resources named algo-trading-*.
data "aws_iam_policy_document" "github_deploy" {
  statement {
    sid       = "Read"
    actions   = ["sts:GetCallerIdentity", "iam:ListOpenIDConnectProviders", "budgets:ViewBudget", "scheduler:ListSchedules"]
    resources = ["*"]
  }
  statement {
    sid     = "Buckets"
    actions = ["s3:*"]
    resources = [
      "arn:aws:s3:::${var.name}-*",
      "arn:aws:s3:::${var.name}-*/*",
    ]
  }
  statement {
    sid       = "Table"
    actions   = ["dynamodb:*"]
    resources = [format(local.own, "dynamodb", "table/${var.name}-*")]
  }
  statement {
    sid     = "Functions"
    actions = ["lambda:*"]
    resources = [
      format(local.own, "lambda", "function:${var.name}-*"),
    ]
  }
  statement {
    sid       = "Schedules"
    actions   = ["scheduler:*"]
    resources = [format(local.own, "scheduler", "schedule/default/${var.name}-*")]
  }
  statement {
    sid       = "Logs"
    actions   = ["logs:*"]
    resources = [format(local.own, "logs", "log-group:/aws/lambda/${var.name}-*")]
  }
  statement {
    sid       = "LogsDescribe"
    actions   = ["logs:DescribeLogGroups", "logs:ListTagsForResource"]
    resources = ["*"]
  }
  statement {
    sid       = "Parameters"
    actions   = ["ssm:PutParameter", "ssm:GetParameter", "ssm:GetParameters", "ssm:DescribeParameters", "ssm:AddTagsToResource", "ssm:ListTagsForResource"]
    resources = ["${local.ssm_arn}/*"]
  }
  statement {
    sid       = "ParametersDescribe"
    actions   = ["ssm:DescribeParameters"]
    resources = ["*"]
  }
  statement {
    sid = "Roles"
    actions = [
      "iam:GetRole", "iam:CreateRole", "iam:DeleteRole", "iam:UpdateRole", "iam:UpdateAssumeRolePolicy",
      "iam:TagRole", "iam:UntagRole", "iam:ListRolePolicies", "iam:ListAttachedRolePolicies",
      "iam:GetRolePolicy", "iam:PutRolePolicy", "iam:DeleteRolePolicy", "iam:PassRole", "iam:ListInstanceProfilesForRole",
    ]
    resources = ["arn:aws:iam::${local.account_id}:role/${var.name}-*"]
  }
  statement {
    sid       = "Oidc"
    actions   = ["iam:GetOpenIDConnectProvider", "iam:CreateOpenIDConnectProvider", "iam:TagOpenIDConnectProvider", "iam:UpdateOpenIDConnectProviderThumbprint"]
    resources = [local.github_oidc_arn]
  }
  statement {
    sid       = "Budget"
    actions   = ["budgets:*"]
    resources = ["arn:aws:budgets::${local.account_id}:budget/${var.name}-*"]
  }
}

resource "aws_iam_role_policy" "github_deploy" {
  name   = "deploy"
  role   = aws_iam_role.github_deploy.id
  policy = data.aws_iam_policy_document.github_deploy.json
}
