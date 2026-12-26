# Rules for GPU workloads. OPA loads the YAML manifests as data, so one rule covers every Deployment.
package lint

containers(d) := d.spec.template.spec.containers

problems contains [name, "runs as root"] if {
	some name, d in data.manifests
	not d.spec.template.spec.securityContext.runAsNonRoot == true
}

problems contains [name, "image version is not fixed"] if {
	some name, d in data.manifests
	some c in containers(d)
	endswith(c.image, ":latest")
}

problems contains [name, "no readiness probe, so traffic arrives before the model is loaded"] if {
	some name, d in data.manifests
	some c in containers(d)
	not c.readinessProbe
}

problems contains [name, "secret written in the manifest"] if {
	some name, d in data.manifests
	some c in containers(d)
	some e in c.env
	regex.match(`(?i)token|key|password`, e.name)
	e.value
}

problems contains [name, "asks for a GPU but does not tolerate the GPU taint"] if {
	some name, d in data.manifests
	some c in containers(d)
	c.resources.limits["nvidia.com/gpu"] > 0
	not tolerates(d)
}

tolerates(d) if {
	some t in d.spec.template.spec.tolerations
	t.key == "nvidia.com/gpu"
}
