output "url" {
  description = "The deployed frontend: the link you submit."
  value       = "http://${aws_eip.app.public_ip}"
}

output "public_ip" {
  description = "The fixed (Elastic) IP of the server."
  value       = aws_eip.app.public_ip
}

output "ssh_command" {
  description = "Log in to the server from the laptop whose IP is in my_ip_cidr."
  value       = "ssh -i ~/.ssh/agrivibes-ec2 ubuntu@${aws_eip.app.public_ip}"
}

output "instance_id" {
  description = "For the console and for stopping or starting the server."
  value       = aws_instance.app.id
}
