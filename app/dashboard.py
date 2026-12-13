DASHBOARD_HTML = r"""<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>TRON_SCAN — Wallet monitor</title>
  <style>
    :root { color-scheme: dark; font-family: Inter, ui-sans-serif, system-ui, sans-serif; background: #0b1020; color: #e8edf7; }
    * { box-sizing: border-box; }
    body { margin: 0; padding: 28px; }
    main { max-width: 1180px; margin: 0 auto; }
    header { display: flex; justify-content: space-between; align-items: center; gap: 16px; margin-bottom: 24px; }
    h1 { margin: 0; font-size: 26px; letter-spacing: -.04em; }
    a { color: #89b4ff; text-decoration: none; }
    .muted { color: #93a0b7; font-size: 13px; }
    .panel { background: #121a2d; border: 1px solid #27334c; border-radius: 14px; padding: 18px; margin-bottom: 16px; }
    .controls { display: grid; grid-template-columns: minmax(240px, 1fr) minmax(180px, 260px) auto auto auto; gap: 10px; }
    input, select, button { min-height: 42px; border-radius: 9px; border: 1px solid #34425e; background: #0c1425; color: #e8edf7; padding: 0 12px; font: inherit; }
    button { cursor: pointer; background: #203b66; border-color: #3d639b; }
    button.secondary { background: #18243a; border-color: #34425e; }
    button:disabled { opacity: .5; cursor: wait; }
    .grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }
    .metric { background: #0c1425; border-radius: 10px; padding: 14px; }
    .metric strong { display: block; font-size: 24px; margin-top: 6px; overflow-wrap: anywhere; }
    .columns { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
    h2 { font-size: 16px; margin: 0 0 12px; }
    .table-wrap { overflow-x: auto; }
    table { border-collapse: collapse; width: 100%; font-size: 13px; white-space: nowrap; }
    th, td { padding: 10px 9px; border-bottom: 1px solid #27334c; text-align: left; }
    th { color: #93a0b7; font-weight: 500; }
    td { max-width: 250px; overflow: hidden; text-overflow: ellipsis; }
    #status { min-height: 20px; margin: 12px 0 0; }
    @media (max-width: 900px) { .controls { grid-template-columns: 1fr 1fr; } .grid { grid-template-columns: repeat(2, 1fr); } .columns { grid-template-columns: 1fr; } }
    @media (max-width: 560px) { body { padding: 16px; } header { align-items: flex-start; flex-direction: column; } .controls, .grid { grid-template-columns: 1fr; } }
  </style>
</head>
<body>
<main>
  <header>
    <div><h1>TRON_SCAN</h1><div class="muted">Мониторинг публичных TRON-кошельков</div></div>
    <a href="/docs">API documentation ↗</a>
  </header>

  <section class="panel">
    <div class="controls">
      <input id="address" placeholder="TRON wallet address" autocomplete="off">
      <select id="wallets"><option value="">Выберите отслеживаемый кошелёк</option></select>
      <button id="track">Добавить</button>
      <button id="sync">Синхронизировать</button>
      <button id="refresh" class="secondary">Обновить</button>
    </div>
    <div id="status" class="muted" role="status">Введите публичный адрес или выберите кошелёк.</div>
  </section>

  <section class="panel">
    <div class="grid">
      <div class="metric"><span class="muted">Всего переводов</span><strong id="total">—</strong></div>
      <div class="metric"><span class="muted">Входящие</span><strong id="incoming">—</strong></div>
      <div class="metric"><span class="muted">Исходящие</span><strong id="outgoing">—</strong></div>
      <div class="metric"><span class="muted">Контрагенты</span><strong id="counterparties">—</strong></div>
    </div>
  </section>

  <div class="columns">
    <section class="panel">
      <h2>Потоки по активам</h2>
      <div class="table-wrap"><table><thead><tr><th>Актив</th><th>Входящие</th><th>Исходящие</th></tr></thead><tbody id="assets"><tr><td colspan="3" class="muted">Нет данных</td></tr></tbody></table></div>
    </section>
    <section class="panel">
      <h2>Частые контрагенты</h2>
      <div class="table-wrap"><table><thead><tr><th>Адрес</th><th>Переводы</th></tr></thead><tbody id="peers"><tr><td colspan="2" class="muted">Нет данных</td></tr></tbody></table></div>
    </section>
  </div>

  <section class="panel">
    <h2>Последние переводы</h2>
    <div class="table-wrap"><table><thead><tr><th>Время</th><th>Тип</th><th>Актив</th><th>Отправитель</th><th>Получатель</th><th>Сумма raw</th><th>TX</th></tr></thead><tbody id="transfers"><tr><td colspan="7" class="muted">Нет данных</td></tr></tbody></table></div>
  </section>

  <section class="panel">
    <h2>Последние транзакции</h2>
    <div class="table-wrap"><table><thead><tr><th>Время</th><th>Хэш</th><th>Отправитель</th><th>Получатель</th><th>Сумма raw</th></tr></thead><tbody id="transactions"><tr><td colspan="5" class="muted">Нет данных</td></tr></tbody></table></div>
  </section>
</main>
<script>
const $ = (id) => document.getElementById(id);
const api = async (path, options = {}) => {
  const response = await fetch(path, {
    ...options,
    headers: { "Content-Type": "application/json", ...(options.headers || {}) }
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.detail || ("HTTP " + response.status));
  return body;
};
const setStatus = (message) => { $("status").textContent = message; };
const currentAddress = () => $("address").value.trim();
const makeCell = (row, value) => {
  const cell = document.createElement("td");
  cell.textContent = value === null || value === undefined || value === "" ? "—" : String(value);
  row.appendChild(cell);
};
const renderRows = (target, rows, columns, emptyColumns) => {
  const body = $(target);
  body.replaceChildren();
  if (!rows.length) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = emptyColumns;
    cell.className = "muted";
    cell.textContent = "Нет данных";
    row.appendChild(cell);
    body.appendChild(row);
    return;
  }
  for (const item of rows) {
    const row = document.createElement("tr");
    for (const column of columns) makeCell(row, column(item));
    body.appendChild(row);
  }
};
const refreshWallets = async () => {
  const wallets = await api("/api/v1/wallets");
  const select = $("wallets");
  const selected = currentAddress();
  select.replaceChildren(new Option("Выберите отслеживаемый кошелёк", ""));
  for (const wallet of wallets) {
    const option = new Option(wallet.address, wallet.address);
    select.add(option);
  }
  if (wallets.some((wallet) => wallet.address === selected)) select.value = selected;
};
const refreshData = async () => {
  const address = currentAddress();
  if (!address) { setStatus("Сначала выберите или добавьте кошелёк."); return; }
  setStatus("Загружаю локальные данные…");
  const root = "/api/v1/wallets/" + encodeURIComponent(address);
  const [analytics, transfers, transactions] = await Promise.all([
    api(root + "/analytics"),
    api(root + "/transfers?limit=20"),
    api(root + "/transactions?limit=20")
  ]);
  $("total").textContent = analytics.total_transfers;
  $("incoming").textContent = analytics.inbound_count;
  $("outgoing").textContent = analytics.outbound_count;
  $("counterparties").textContent = analytics.top_counterparties.length;
  renderRows("assets", analytics.assets, [
    (item) => (item.token_symbol || item.asset_type.toUpperCase()) + " (" + item.asset_type + ")",
    (item) => item.inbound_amount + " · " + item.inbound_count,
    (item) => item.outbound_amount + " · " + item.outbound_count
  ], 3);
  renderRows("peers", analytics.top_counterparties, [
    (item) => item.address, (item) => item.transfer_count
  ], 2);
  renderRows("transfers", transfers.transfers, [
    (item) => new Date(item.block_timestamp).toLocaleString(),
    (item) => item.source,
    (item) => item.token_symbol || item.asset_type,
    (item) => item.from_address,
    (item) => item.to_address,
    (item) => item.amount_raw,
    (item) => item.tx_hash
  ], 7);
  renderRows("transactions", transactions.transactions, [
    (item) => new Date(item.block_timestamp).toLocaleString(),
    (item) => item.tx_hash,
    (item) => item.from_address,
    (item) => item.to_address,
    (item) => item.amount
  ], 5);
  setStatus("Данные из локальной базы обновлены.");
};
$("wallets").addEventListener("change", (event) => {
  $("address").value = event.target.value;
  refreshData().catch((error) => setStatus(error.message));
});
$("track").addEventListener("click", async () => {
  try {
    const address = currentAddress();
    await api("/api/v1/wallets/" + encodeURIComponent(address) + "/track", { method: "POST" });
    await refreshWallets();
    $("wallets").value = address;
    setStatus("Кошелёк добавлен в мониторинг.");
  } catch (error) { setStatus(error.message); }
});
$("sync").addEventListener("click", async () => {
  try {
    const address = currentAddress();
    if (!address) throw new Error("Введите или выберите адрес.");
    setStatus("Синхронизирую данные из TronScan…");
    const result = await api("/api/v1/wallets/" + encodeURIComponent(address) + "/sync", {
      method: "POST", body: JSON.stringify({})
    });
    await refreshData();
    setStatus("Готово: добавлено транзакций " + result.inserted + ", переводов " + result.transfer_inserted + ".");
  } catch (error) { setStatus(error.message); }
});
$("refresh").addEventListener("click", () => refreshData().catch((error) => setStatus(error.message)));
refreshWallets().catch((error) => setStatus(error.message));
</script>
</body>
</html>
"""
