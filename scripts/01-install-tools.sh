#!/usr/bin/env bash
# Install pinned Minikube, kubectl and Helm into ~/.local/bin (no sudo), checksums verified
set -euo pipefail
source "$(dirname "$0")/env.sh"
MINIKUBE=v1.39.0 KUBECTL=v1.35.0 HELM=v4.3.3
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT; cd "$tmp"
mkdir -p "$HOME/.local/bin"
get() { curl -fsSL --retry 3 "$1" -o "$2"; }

( u=https://github.com/kubernetes/minikube/releases/download/$MINIKUBE/minikube-linux-amd64
  get $u minikube; get $u.sha256 minikube.sha
  echo "$(awk '{print $1}' minikube.sha)  minikube" | sha256sum -c -
  install -m 0755 minikube "$HOME/.local/bin/minikube" ) & a=$!
( u=https://dl.k8s.io/release/$KUBECTL/bin/linux/amd64/kubectl
  get $u kubectl; get $u.sha256 kubectl.sha
  echo "$(awk '{print $1}' kubectl.sha)  kubectl" | sha256sum -c -
  install -m 0755 kubectl "$HOME/.local/bin/kubectl" ) & b=$!
( f=helm-$HELM-linux-amd64.tar.gz
  get https://get.helm.sh/$f $f; get https://get.helm.sh/$f.sha256sum helm.sha
  sha256sum -c helm.sha
  tar xzf $f; install -m 0755 linux-amd64/helm "$HOME/.local/bin/helm" ) & c=$!
wait $a; wait $b; wait $c

minikube version --short
kubectl version --client | head -1
helm version --short
