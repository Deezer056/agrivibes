variable "region" {
  description = "The project's assigned AWS Region. Everything is created here."
  type        = string
  default     = "ap-southeast-2"
}

variable "aws_profile" {
  description = "The AWS CLI profile to use (aws login --profile agrivibe)."
  type        = string
  default     = "agrivibe"
}

variable "instance_type" {
  description = "A type your free plan allows (t3.small, c7i-flex.large, m7i-flex.large ...). t3.small plus 4 GB swap fits the 4 containers; change to c7i-flex.large (4 GB) if builds run out of memory."
  type        = string
  default     = "t3.small"
}

variable "my_ip_cidr" {
  description = "Your public IP as a /32. Only this address may SSH in. Update it if your home IP changes."
  type        = string

  validation {
    condition     = can(cidrhost(var.my_ip_cidr, 0)) && endswith(var.my_ip_cidr, "/32")
    error_message = "my_ip_cidr must be one address, such as 203.0.113.7/32, never 0.0.0.0/0."
  }
}

variable "ssh_public_key_path" {
  description = "The public half of the SSH key. The private half never leaves your laptop."
  type        = string
}

variable "repo_url" {
  description = "The fork the server clones and runs with Docker Compose."
  type        = string
  default     = "https://github.com/Deezer056/agrivibes.git"
}

variable "budget_email" {
  description = "Where AWS Budgets sends cost alerts."
  type        = string

  validation {
    condition     = can(regex("^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$", var.budget_email)) && !endswith(var.budget_email, "@example.com")
    error_message = "budget_email must be your real email address, not the example placeholder."
  }
}

variable "monthly_budget_usd" {
  description = "The monthly cost, before credits, that triggers alerts at 50, 80 and 100 percent."
  type        = number
  default     = 25
}
