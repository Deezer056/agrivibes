# The default VPC: public subnets and an internet gateway already exist, so there is no NAT gateway to pay for.
data "aws_vpc" "default" {
  default = true
}

data "aws_subnets" "default" {
  filter {
    name   = "vpc-id"
    values = [data.aws_vpc.default.id]
  }
  filter {
    name   = "default-for-az"
    values = ["true"]
  }
}

# The firewall. Spec, Part C: only the frontend is public, plus SSH from the developer's IP.
# The backend (8000), FieldSat (8001) and Postgres (5432) publish no port in compose.yaml,
# and nothing here opens them either: they are reachable only inside the Compose network.
resource "aws_security_group" "app" {
  name        = "agrivibes-ec2"
  description = "AgriVibe on EC2: frontend public, SSH from one IP"
  vpc_id      = data.aws_vpc.default.id

  tags = { Name = "agrivibes-ec2" }
}

resource "aws_vpc_security_group_ingress_rule" "frontend" {
  security_group_id = aws_security_group.app.id
  description       = "Gradio frontend (FRONTEND_PORT=80 in the server's .env)"
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = 80
  to_port           = 80
}

resource "aws_vpc_security_group_ingress_rule" "ssh" {
  security_group_id = aws_security_group.app.id
  description       = "SSH from the developer's IP only"
  cidr_ipv4         = var.my_ip_cidr
  ip_protocol       = "tcp"
  from_port         = 22
  to_port           = 22
}

# Outbound is open: the server pulls images and packages, and calls OpenAI, Pinecone, Copernicus and Langfuse.
resource "aws_vpc_security_group_egress_rule" "all" {
  security_group_id = aws_security_group.app.id
  description       = "All outbound"
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "-1"
}
