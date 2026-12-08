# Spec, Part C: an AWS budget alert. It watches the whole account (this EC2 stack and anything else),
# measured before credits, so it shows real usage even while credits pay the bill.
# Alerts are evaluated about once a day, so they warn, they do not stop anything.
resource "aws_budgets_budget" "monthly" {
  name         = "agrivibes-monthly"
  budget_type  = "COST"
  limit_amount = tostring(var.monthly_budget_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  cost_types {
    include_credit = false
    include_refund = false
  }

  # One notification per threshold: at 50, 80 and 100 percent of actual spend.
  dynamic "notification" {
    for_each = [50, 80, 100]
    content {
      notification_type          = "ACTUAL"
      comparison_operator        = "GREATER_THAN"
      threshold                  = notification.value
      threshold_type             = "PERCENTAGE"
      subscriber_email_addresses = [var.budget_email]
    }
  }

  # And an early warning when the month is forecast to go over.
  notification {
    notification_type          = "FORECASTED"
    comparison_operator        = "GREATER_THAN"
    threshold                  = 100
    threshold_type             = "PERCENTAGE"
    subscriber_email_addresses = [var.budget_email]
  }
}
