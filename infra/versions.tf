terraform {
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }

  # State lives in the same S3 bucket as the ECS lesson, under its own key, so the two stacks never touch.
  backend "s3" {
    bucket       = "agrivibe-tfstate-195408553931"
    key          = "agrivibes/ec2.tfstate"
    region       = "ap-southeast-2"
    profile      = "agrivibe"
    encrypt      = true
    use_lockfile = true # a lockfile in S3 stops two applies running at once
  }
}

provider "aws" {
  region  = var.region
  profile = var.aws_profile

  # Every resource gets these tags, so the console and the bill show what belongs to this project.
  default_tags {
    tags = {
      Project   = "agrivibes"
      ManagedBy = "terraform"
    }
  }
}
