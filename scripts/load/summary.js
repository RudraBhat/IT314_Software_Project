// Compact text summary of a k6 run (no external dependency, so the test runs offline).
const KINDS = ['public', 'citizen_read', 'citizen_write', 'dispatcher'];

export function textSummary(data) {
  const metric = (name) => (data.metrics[name] ? data.metrics[name].values : null);
  const ms = (value) => `${Math.round(value)} ms`;
  const requests = metric('http_reqs');
  const failed = metric('http_req_failed');
  const checks = metric('checks');
  const lines = [
    '',
    `requests ${requests.count}   throughput ${requests.rate.toFixed(1)} req/s   ` +
      `failed ${(failed.rate * 100).toFixed(2)}%   checks passed ${(checks.rate * 100).toFixed(2)}%   ` +
      `peak virtual users ${data.metrics.vus_max.values.max}`,
  ];
  for (const kind of KINDS) {
    const v = metric(`http_req_duration{kind:${kind}}`);
    if (v) {
      lines.push(`${kind.padEnd(14)} p50 ${ms(v.med).padEnd(9)} p95 ${ms(v['p(95)']).padEnd(9)} ` +
        `p99 ${ms(v['p(99)']).padEnd(9)} max ${ms(v.max)}`);
    }
  }
  const broken = [];
  for (const [name, m] of Object.entries(data.metrics)) {
    for (const [rule, result] of Object.entries(m.thresholds || {})) {
      if (!result.ok) broken.push(`${name} ${rule}`);
    }
  }
  lines.push(broken.length ? `THRESHOLDS FAILED: ${broken.join('; ')}` : 'All thresholds passed.');
  return `${lines.join('\n')}\n`;
}
