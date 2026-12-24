# The webhook listing from section III.E of the paper, unchanged apart from plain quote marks.
# Used only to show how the original behaves. Never part of the deployed pipeline.
from flask import Flask, request
from kubernetes import client, config
import os
app = Flask(__name__)
if os.getenv('KUBERNETES_SERVICE_HOST'):
    config.load_incluster_config()
else:
    config.load_kube_config()
v1 = client.CoreV1Api()
@app.route('/falco-alert', methods=['POST'])
def receive_alert():
    alert = request.get_json()
    ns = alert.get('output_fields', {}).get('k8s.ns.name')
    pod_name = alert.get('output_fields', {}).get('k8s.pod.name')
    patch = {"metadata": {"labels": {"falco": "miner"}}}
    try:
        v1.patch_namespaced_pod(pod_name, ns, patch)
        print(f"Patched pod '{ns}/{pod_name}' with label falco=miner")
    except Exception as e:
        print(f"Failed to patch pod: {e}")
    return '', 204
if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000)
