// Supplied model of the Kubernetes scheduler: filter the nodes, score what is left, place one pod at a time.
// It reads the YAML manifests through OPA. It covers GPUs, labels and taints, and leaves out everything else.
import fs from 'node:fs';

const ask = async (path) => (await (await fetch(`http://opa:8181/v1/data/${path}`)).json()).result;
const s = JSON.parse(fs.readFileSync('settings.json', 'utf8'));
const [head, ...lines] = fs.readFileSync('nodes.csv', 'utf8').trim().split('\n');
const nodes = lines.map((line) => Object.fromEntries(line.split(',').map((v, i) => [head.split(',')[i], v])));

const pods = Object.values(await ask('manifests'))
  .sort((a, b) => a.metadata.annotations['lab.example/order'] - b.metadata.annotations['lab.example/order'])
  .flatMap((d) => Array.from({ length: d.spec.replicas }, (_, i) => {
    const spec = d.spec.template.spec;
    return {
      name: `${d.metadata.name}-${i + 1}`, gpus: Number(spec.containers[0].resources.limits['nvidia.com/gpu'] ?? 0),
      needs: Number(d.metadata.annotations['lab.example/gpu-memory-gib']), label: spec.nodeSelector?.['gpu-type'],
      tolerates: (spec.tolerations ?? []).some((t) => t.key === 'nvidia.com/gpu'),
    };
  }));

const rows = [];
for (const setup of s.setups) {
  const free = Object.fromEntries(nodes.map((n) => [n.name, Number(n.gpus)]));
  for (const pod of pods) {
    const why = {}, fits = [];
    for (const n of nodes) {
      let reason = '';
      if (n.tainted === 'yes' && !pod.tolerates) reason = 'untolerated taint';
      else if (pod.label && pod.label !== n.gpu_type) reason = 'label does not match';
      else if (setup.match === 'attributes' && pod.needs > Number(n.gpu_memory_gib)) reason = 'card too small';
      else if (free[n.name] < pod.gpus) reason = 'not enough free GPUs';
      if (reason) why[reason] = (why[reason] ?? 0) + 1; else fits.push(n);
    }
    // Score by the share of GPUs that would be in use: spread prefers the emptiest node, pack the fullest.
    const used = (n) => (Number(n.gpus) - free[n.name] + pod.gpus) / Number(n.gpus);
    fits.sort((a, b) => (setup.score === 'pack' ? used(b) - used(a) : used(a) - used(b)) || a.name.localeCompare(b.name));
    const node = fits[0];
    if (node) free[node.name] -= pod.gpus;
    const reasons = Object.entries(why).sort().map(([k, v]) => `${v} ${k}`).join('; ');
    rows.push([setup.name, pod.name, pod.gpus, node?.name ?? '', node ? (pod.needs <= Number(node.gpu_memory_gib)) : '', node ? '' : `0 of ${nodes.length} nodes: ${reasons}`]);
  }
  for (const n of nodes) rows.push([setup.name, `free on ${n.name}`, free[n.name], n.name, '', '']);
}
fs.writeFileSync('out/placement.csv', ['setup,pod,gpus,node,model_fits_card,pending_because', ...rows.map((r) => r.join(',')), ''].join('\n'));
fs.writeFileSync('out/lint.csv', ['deployment,problem', ...(await ask('lint/problems')).map(([a, b]) => `${a},"${b}"`), ''].join('\n'));
