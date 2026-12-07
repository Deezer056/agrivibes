# The newest Ubuntu 24.04 image from Canonical (owner 099720109477).
data "aws_ami" "ubuntu" {
  most_recent = true
  owners      = ["099720109477"]

  filter {
    name   = "name"
    values = ["ubuntu/images/hvm-ssd-gp3/ubuntu-noble-24.04-amd64-server-*"]
  }
}

# Only the public half of the key goes to AWS. The private half stays in ~/.ssh on the laptop.
resource "aws_key_pair" "deployer" {
  key_name   = "agrivibes-ec2"
  public_key = file(var.ssh_public_key_path)
}

resource "aws_instance" "app" {
  ami                    = data.aws_ami.ubuntu.id
  instance_type          = var.instance_type
  subnet_id              = data.aws_subnets.default.ids[0]
  vpc_security_group_ids = [aws_security_group.app.id]
  key_name               = aws_key_pair.deployer.key_name

  # Installs Docker and clones the fork on first boot. No secrets here: user_data is readable by anyone
  # with EC2 access, and it is stored in the Terraform state. The .env is copied over SSH instead.
  user_data = templatefile("${path.module}/user_data.sh", { repo_url = var.repo_url })

  root_block_device {
    volume_size = 30
    volume_type = "gp3"
    encrypted   = true
  }

  # IMDSv2 only: a stolen request from the app cannot read the instance's metadata.
  metadata_options {
    http_endpoint = "enabled"
    http_tokens   = "required"
  }

  lifecycle {
    # A newer Ubuntu image must not replace the running server, and with it the Postgres volume.
    ignore_changes = [ami, user_data]
  }

  tags = { Name = "agrivibes" }
}

# A fixed public address: the URL you submit stays the same if the instance is stopped and started.
resource "aws_eip" "app" {
  instance = aws_instance.app.id
  domain   = "vpc"

  tags = { Name = "agrivibes" }
}
