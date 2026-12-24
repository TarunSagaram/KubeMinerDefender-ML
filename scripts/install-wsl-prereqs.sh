#!/usr/bin/env bash
set -euo pipefail

if ! grep -qi 'ubuntu' /etc/os-release; then
  echo 'This setup script is intended for Ubuntu WSL.' >&2
  exit 1
fi

sudo -v
sudo apt-get update
sudo apt-get install -y ca-certificates curl conntrack socat docker.io
sudo systemctl enable --now docker

KUBECTL_VERSION="$(curl -fsSL https://dl.k8s.io/release/stable.txt)"
curl -fsSLo /tmp/kubectl "https://dl.k8s.io/release/${KUBECTL_VERSION}/bin/linux/amd64/kubectl"
sudo install -o root -g root -m 0755 /tmp/kubectl /usr/local/bin/kubectl
rm -f /tmp/kubectl

curl -fsSLo /tmp/minikube https://storage.googleapis.com/minikube/releases/latest/minikube-linux-amd64
sudo install -o root -g root -m 0755 /tmp/minikube /usr/local/bin/minikube
rm -f /tmp/minikube

curl -fsSLo /tmp/get_helm.sh https://raw.githubusercontent.com/helm/helm/main/scripts/get-helm-3
sudo bash /tmp/get_helm.sh
rm -f /tmp/get_helm.sh

printf '\nInstalled versions:\n'
docker --version
minikube version
kubectl version --client
helm version --short
printf '\nDocker daemon:\n'
docker info --format 'Server {{.ServerVersion}}'
printf '\nWSL kernel: '
uname -r
