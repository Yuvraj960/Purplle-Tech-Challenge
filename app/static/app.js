async function getJson(path) {
  const response = await fetch(path);
  if (!response.ok) throw new Error(path);
  return response.json();
}

function pct(value) {
  return `${Math.round((value || 0) * 1000) / 10}%`;
}

function row(left, right, badge) {
  return `<div class="row"><span>${left}</span><strong>${right}</strong>${badge ? `<span class="badge">${badge}</span>` : ""}</div>`;
}

async function refresh() {
  const store = document.getElementById("store").value;
  const [metrics, heatmap, funnel, anomalies, health] = await Promise.all([
    getJson(`/stores/${store}/metrics`),
    getJson(`/stores/${store}/heatmap`),
    getJson(`/stores/${store}/funnel`),
    getJson(`/stores/${store}/anomalies`),
    getJson("/health")
  ]);

  document.getElementById("visitors").textContent = metrics.unique_visitors;
  document.getElementById("conversion").textContent = pct(metrics.conversion_rate);
  document.getElementById("queue").textContent = metrics.queue_depth;
  document.getElementById("abandonment").textContent = pct(metrics.abandonment_rate);

  document.getElementById("heatmap").innerHTML = heatmap.zones.map(zone => `
    <tr>
      <td>${zone.zone_id}</td>
      <td>${zone.visit_frequency}</td>
      <td>${zone.average_dwell_seconds}s</td>
      <td>${zone.normalized_score}</td>
    </tr>
  `).join("") || `<tr><td colspan="4">No zone activity</td></tr>`;

  document.getElementById("funnel").innerHTML = funnel.stages
    .map(stage => row(stage.stage, stage.count, pct(stage.conversion_from_entry))).join("");

  document.getElementById("anomalies").innerHTML = anomalies.anomalies.length
    ? anomalies.anomalies.map(item => row(item.type, item.severity, item.zone_id || "")).join("")
    : row("No active anomalies", "OK");

  const storeHealth = health.stores[store];
  document.getElementById("health").innerHTML = storeHealth
    ? row(storeHealth.status, `${storeHealth.lag_seconds}s lag`)
    : row("No events received", "WAITING");

  document.getElementById("updated").textContent = new Date().toLocaleTimeString();
}

refresh().catch(console.error);
setInterval(() => refresh().catch(console.error), 4000);
