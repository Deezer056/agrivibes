#!/bin/bash
# Runs once, as root, on the server's first boot. Progress: /var/log/cloud-init-output.log
set -euxo pipefail

# 4 GB of swap: t3.small has 2 GB of memory, so a Docker build that spikes past it slows down instead of being killed.
fallocate -l 4G /swapfile
chmod 600 /swapfile
mkswap /swapfile
swapon /swapfile
echo '/swapfile none swap sw 0 0' >> /etc/fstab

# Docker Engine and the Compose plugin, from Docker's own apt repository.
apt-get update
apt-get install -y ca-certificates curl git
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" > /etc/apt/sources.list.d/docker.list
apt-get update
apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
systemctl enable --now docker
usermod -aG docker ubuntu # the ubuntu user can run docker without sudo

# The app. The .env is copied over SSH afterwards; it is never in user_data.
git clone ${repo_url} /home/ubuntu/agrivibes
chown -R ubuntu:ubuntu /home/ubuntu/agrivibes

touch /home/ubuntu/READY # a marker: first-boot setup finished
