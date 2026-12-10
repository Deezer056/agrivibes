# Deployment guide: AgriVibe on AWS EC2

One EC2 server runs this fork's `compose.yaml`: frontend, backend, FieldSat (live data) and Postgres.
Terraform in `infra/` creates the server and everything around it. This guide is enough to redeploy from
scratch.

## What gets created

| Resource | Setting | Why |
|---|---|---|
| EC2 instance | Ubuntu 24.04, `t3.small`, 30 GB encrypted gp3, IMDSv2 only | The free plan allows only some types (see [Instance type](#instance-type)); 4 GB swap covers build peaks |
| Security group | **80 from anywhere** (frontend), **22 from one IP** (SSH), all outbound | Only the frontend is public. Backend 8000, FieldSat 8001 and Postgres 5432 publish no port and are reachable only inside the Compose network |
| Elastic IP | fixed public address | The submitted URL survives a stop and start |
| Key pair | your SSH public key | Key login only; the private key never leaves your laptop |
| AWS budget | $25/month before credits, emails at 50/80/100 % and on forecast | Cost control |
| Network | the Region's default VPC, public subnet, **no NAT gateway** | Cheapest; the server needs only outbound internet |

Region: **ap-southeast-2** (Sydney) for everything. Terraform state: the S3 bucket
`agrivibe-tfstate-<account id>` under the key `agrivibes/ec2.tfstate`, with an S3 lockfile.

```
Internet ──:80──► EC2 security group ──► frontend :7860 (published as 80)
   you   ──:22──►  (your IP only)            │  Compose network (private)
                                              ├─► backend :8000 ─► Postgres :5432
                                              └─► FieldSat :8001 ─► Copernicus, Open-Meteo
backend ─► OpenAI · Pinecone · Langfuse (outbound)
```

## Prerequisites

- AWS CLI **2.32 or later**, Terraform **1.10 or later**, an OpenSSH client (built into Windows 10/11).
- An AWS profile for the project: `aws login --profile agrivibe`. If the browser hand-off does not reach the
  CLI, run it in your own terminal (not an IDE agent's sandboxed shell).
- The S3 state bucket (created once, in the Level 7 lesson). For a new account, create a versioned,
  encrypted bucket and put its name in `infra/versions.tf`.
- A filled-in `.env` (copy `.env.example`; see the README's environment table).

## 1. SSH key

```powershell
New-Item -ItemType Directory -Force "$env:USERPROFILE\.ssh" | Out-Null
ssh-keygen -t ed25519 -f "$env:USERPROFILE\.ssh\agrivibes-ec2" -C "agrivibes-ec2"
ssh-keygen -y -f "$env:USERPROFILE\.ssh\agrivibes-ec2"   # proves the passphrase works before AWS gets the key
```

Use a real passphrase (several words) or none; the key file never leaves the laptop.

## 2. Your variables

Copy `infra/terraform.tfvars.example` to `infra/terraform.tfvars` (git-ignored) and fill it in:

```hcl
my_ip_cidr          = "203.0.113.7/32"                      # curl https://checkip.amazonaws.com
ssh_public_key_path = "C:/Users/you/.ssh/agrivibes-ec2.pub"
budget_email        = "you@example.com"
```

`my_ip_cidr` must be a single `/32` address and `budget_email` a real address; both are validated.

## 3. Create the server

```powershell
cd infra
terraform init
terraform plan     # expect 8 to add, 0 to destroy on a fresh account
terraform apply
```

The outputs give `url`, `public_ip`, `ssh_command` and `instance_id`. On first boot, `user_data.sh` adds swap,
installs Docker and the Compose plugin, clones the fork and writes `~/READY` (about 3 to 5 minutes; progress
in `/var/log/cloud-init-output.log`).

## 4. Secrets and start

From the laptop (the `.env` goes over SSH; it is never in git, Terraform state or user data):

```powershell
scp -i "$env:USERPROFILE\.ssh\agrivibes-ec2" .env ubuntu@<public_ip>:/home/ubuntu/agrivibes/.env
ssh -i "$env:USERPROFILE\.ssh\agrivibes-ec2" ubuntu@<public_ip>
```

On the server:

```bash
cd ~/agrivibes
chmod 600 .env && sed -i 's/\r$//' .env       # private, and no Windows line endings inside the keys
grep -q '^FRONTEND_PORT=' .env && sed -i 's/^FRONTEND_PORT=.*/FRONTEND_PORT=80/' .env || echo 'FRONTEND_PORT=80' >> .env
docker compose up -d --build                   # about 5 to 10 minutes the first time
docker compose ps                              # 4 services Up
```

## 5. Check it

```bash
# from the laptop: only 22 and 80 should be open
for p in 22 80 8000 8001 5432 7860; do (timeout 5 bash -c "echo > /dev/tcp/<public_ip>/$p" && echo "$p open") || echo "$p closed"; done
curl -s -o /dev/null -w "%{http_code}\n" http://<public_ip>/        # 200
curl -s -o /dev/null -w "%{http_code}\n" http://<public_ip>/docs    # 404: the backend is not reachable
```

Then ask a question at `http://<public_ip>` and find its trace in Langfuse under the `production`
environment.

## Production settings

| Setting | Where |
|---|---|
| No auto-reload | The backend image runs uvicorn with one worker and no `--reload` (`backend/Dockerfile`) |
| `LANGFUSE_ENVIRONMENT=production` | `compose.yaml` default for the backend |
| Timeouts of at least 180 s | `AGRIVIBE_TIMEOUT=180` for the frontend's calls to the backend; there is no reverse proxy or load balancer in front |
| Restart after reboot | Every service has `restart: unless-stopped`, and Docker starts on boot |

## Day-2 operations

| Task | How |
|---|---|
| Deploy new code | `ssh` in, then `cd ~/agrivibes && git pull && docker compose up -d --build` |
| Change a secret | edit `~/agrivibes/.env` on the server, then `docker compose up -d` (recreates changed services) |
| Logs | `docker compose logs backend --tail 100` |
| Your home IP changed (SSH times out) | update `my_ip_cidr`, then `terraform apply` (changes only the SSH rule) |
| Builds run out of memory (exit 137) | set `instance_type = "c7i-flex.large"` in `terraform.tfvars`, `terraform apply`: the same server stops and starts with 4 GB; disk, data and IP are kept |
| Lost the SSH key or passphrase | new key, then `terraform apply -replace="aws_key_pair.deployer" -replace="aws_instance.app"` (a new server: redo step 4) |
| Stop paying for compute between sessions | `aws ec2 stop-instances --instance-ids <instance_id> --profile agrivibe`; the Elastic IP and disk still cost a little |

## Instance type

This account is on the AWS free plan, which refuses types outside its list
(`InvalidParameterCombination: The specified instance type is not eligible for Free Tier`). List them with:

```powershell
aws ec2 describe-instance-types --filters Name=free-tier-eligible,Values=true --query "InstanceTypes[].[InstanceType,MemoryInfo.SizeInMiB]" --output table --profile agrivibe --region ap-southeast-2
```

On-demand prices in Sydney when this was set up: `t3.small` (2 GB) $0.0264/h, `c7i-flex.large` (4 GB)
$0.1107/h, `m7i-flex.large` (8 GB) $0.1197/h. `t3.small` with 4 GB swap was chosen as the cheapest that fits.
I first tried `t3.medium`, but the free plan refused it, so I switched to `t3.small` and added 4 GB swap
so the four containers fit in 2 GB of memory.

## Cost control

- **AWS:** the `agrivibes-monthly` budget emails at 50, 80 and 100 % of $25 (actual, before credits) and when
  the month is forecast to go over. Alerts are checked about once a day.
- **OpenAI:** the course's key and its spending limit are managed by the course.
- **Running cost:** about $0.63/day for the instance, plus the Elastic IP and 30 GB disk.
- **My routine:** I check the budget alerts about once a day, and I will tear the server down with
  `terraform destroy` after the viva.

## Teardown plan

Keep the deployment running until the viva is complete. After assessment:

```powershell
cd infra
terraform destroy      # removes the server, disk (and the Postgres data on it), Elastic IP, firewall, key pair and budget
```

Then check nothing is left: in the EC2 console (Sydney) no instance, volume or Elastic IP tagged
`Project = agrivibes`. The S3 state bucket is shared with the Level 7 stack and is not removed by this
destroy; delete it only when no stack uses it.
