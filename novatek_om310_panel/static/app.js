/* Логика клиентского интерфейса Панели управления Новатек ОМ-310 */

const ENUM_OPTIONS = {
  set_rpn_mode: [
    { v: 0, label: "Отдельно по каждой фазе (по 10 кВт на фазу)" },
    { v: 1, label: "Общая мощность 30 кВт с допуском 20% перекоса (рекомендуется)" },
    { v: 2, label: "Только общая сумма по трем фазам" },
  ],
  set_rrs_mode: [
    { v: 0, label: "Сигнализация аварии (кондиционеры KM2 обесточены)" },
    { v: 1, label: "Реле времени" },
    { v: 2, label: "Управление 2-й ступенью: KM2 Кондиционеры (рабочий режим)" },
    { v: 3, label: "Сигнализация по реактивной мощности" },
    { v: 4, label: "Сигнализация превышения 1-го порога" },
  ],
  set_r2r_mode: [
    { v: 0, label: "Выдержать полную паузу в минутах (защита компрессоров)" },
    { v: 1, label: "Сразу как только мощность упадет ниже порога возврата" },
    { v: 2, label: "По паузе или по спаду мощности (что раньше)" },
  ],
  set_arr_enable: [
    { v: 0, label: "Выключен (включать только вручную)" },
    { v: 1, label: "Включен (автоматически возвращать питание)" },
  ],
  set_cci_mode: [
    { v: 0, label: "Выключена (правильно, когда отключается только сауна KM1)" },
    { v: 1, label: "Только предупреждение на экране" },
    { v: 2, label: "Авария с блокировкой (только если реле рубит весь ввод дома)" },
  ],
  set_dud_mode: [
    { v: 0, label: "Выключено (защита от случайных команд по сети)" },
    { v: 1, label: "Разрешено ручное отключение кнопкой по сети" },
    { v: 2, label: "Полное внешнее управление" },
  ],
  cmd_load_enable: [
    { v: 1, label: "Нагрузка включена (штатная работа)" },
    { v: 0, label: "Отключить нагрузку вручную" },
  ],
};

const FIELD_ORDER = [
  "set_pnn_kw",
  "set_rpn_mode",
  "set_rrs_mode",
  "set_p1f_pct",
  "set_t1n_sec",
  "set_t1f_min",
  "set_p2f_pct",
  "set_t2n_sec",
  "set_t2f_min",
  "set_p2n_pct",
  "set_r2r_mode",
  "set_arr_enable",
  "set_cci_mode",
  "set_dud_mode",
  "cmd_load_enable",
];

let latestState = null;
let formBuilt = false;
let inputsInitialized = false;

// Форматирование числа с запятой и нужным числом знаков
function fmt(val, digits = 1) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) {
    return "--";
  }
  return Number(val).toFixed(digits).replace(".", ",");
}

// Показ всплывающего сообщения о результате записи уставок
function showToast(msg, isErr = false) {
  const box = document.getElementById("writeToast");
  box.textContent = msg;
  box.className = "toast show " + (isErr ? "err" : "ok");
}

// Построение карточек всех 14 редактируемых уставок ОМ-310
function buildSettingsForm(specMap) {
  const grid = document.getElementById("settingsGrid");
  const blocks = [];
  for (const key of FIELD_ORDER) {
    const spec = specMap[key];
    if (!spec) continue;
    const opts = ENUM_OPTIONS[key];
    let controlHtml = "";
    if (opts) {
      const optTags = opts
        .map((o) => `<option value="${o.v}">${o.label}</option>`)
        .join("");
      controlHtml = `<select id="inp_${key}">${optTags}</select>`;
    } else {
      controlHtml = `<input type="number" id="inp_${key}" min="${spec.min}" max="${spec.max}" step="1">`;
    }
    blocks.push(`
      <div class="field-box">
        <div class="field-top">
          <span class="field-label">${spec.title}</span>
          <span class="field-cur" id="cur_${key}">В приборе: --</span>
        </div>
        <div class="field-row">
          ${controlHtml}
          <button type="button" class="btn btn-primary" onclick="writeSingle('${key}')">Записать</button>
        </div>
        <div class="field-hint">${spec.hint}</div>
        <div class="field-factory">У производителя ОМ-310: параметр ${spec.code} (регистр ${spec.reg}), ${spec.factory_name || spec.title}</div>
      </div>
    `);
  }
  grid.innerHTML = blocks.join("");
  formBuilt = true;
}

// Копирование текущих значений из памяти ОМ-310 в поля ввода формы
function syncInputsFromDevice(settings, force = false) {
  if (!settings) return;
  for (const key of FIELD_ORDER) {
    const el = document.getElementById("inp_" + key);
    const curEl = document.getElementById("cur_" + key);
    const val = settings[key];
    if (curEl) {
      curEl.textContent = val !== null && val !== undefined ? `В приборе: ${val}` : "В приборе: --";
    }
    if (el && val !== null && val !== undefined) {
      if (force || (!inputsInitialized && document.activeElement !== el)) {
        el.value = String(val);
      }
    }
  }
  if (Object.values(settings).some((v) => v !== null && v !== undefined)) {
    inputsInitialized = true;
  }
}

// Запись одного параметра в ОМ-310 по кнопке рядом с полем
async function writeSingle(key) {
  const el = document.getElementById("inp_" + key);
  if (!el) return;
  const numVal = Number(el.value);
  await sendWriteRequest({ [key]: numVal });
}

// Запись всех заполненных полей формы разом
async function saveAllEdited() {
  const payload = {};
  for (const key of FIELD_ORDER) {
    const el = document.getElementById("inp_" + key);
    if (el && el.value !== "") {
      payload[key] = Number(el.value);
    }
  }
  await sendWriteRequest(payload);
}

// Отправка POST-запроса записи уставок на сервер аддона
async function sendWriteRequest(valuesObj) {
  try {
    const resp = await fetch("./api/write", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ values: valuesObj }),
    });
    const data = await resp.json();
    if (!resp.ok || !data.ok) {
      showToast("Ошибка записи: " + (data.error || resp.statusText), true);
      return;
    }
    const r = data.result || {};
    if (!r.template_ready) {
      showToast(
        `Команда отправлена (${r.sent_count} пар.), но на контроллере Wiren Board еще не применен новый шаблон с каналами set_*.`,
        true
      );
    } else {
      showToast(`Уставки отправлены в ОМ-310 (${r.sent_count} пар.). Через 1-2 секунды обновится подтверждение из прибора.`);
    }
    setTimeout(pollState, 1200);
  } catch (err) {
    showToast("Ошибка связи с сервером панели: " + err, true);
  }
}

// Применение готового профиля уставок под ВРЩ 30 кВт
async function applyPreset(presetId) {
  try {
    const resp = await fetch("./api/preset", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ preset: presetId }),
    });
    const data = await resp.json();
    if (!resp.ok || !data.ok) {
      showToast("Ошибка применения профиля: " + (data.error || resp.statusText), true);
      return;
    }
    const vals = (data.result && data.result.values) || {};
    for (const [k, v] of Object.entries(vals)) {
      const el = document.getElementById("inp_" + k);
      if (el) el.value = String(v);
    }
    showToast("Рабочий профиль уставок 30 кВт отправлен в ОМ-310. Проверьте включение реле К2 (KM2 Кондиционеры).");
    setTimeout(pollState, 1300);
  } catch (err) {
    showToast("Ошибка отправки профиля: " + err, true);
  }
}

// Оценка цвета напряжения по ГОСТ 32144-2013 (207..253 В)
function uClass(u) {
  if (u === null || u === undefined) return "";
  if (u < 195 || u > 255) return "val-bad";
  if (u < 207 || u > 250) return "val-low";
  return "val-good";
}

// Отрисовка всего состояния на странице
function renderState(st) {
  latestState = st;
  if (!formBuilt && st.settings_spec) {
    buildSettingsForm(st.settings_spec);
  }

  const mqtt = st.mqtt || {};
  const om = st.om || {};
  const aft = st.after_stab || {};
  const settings = st.settings || {};

  // Верхние индикаторы связи
  const bMqtt = document.getElementById("badgeMqtt");
  if (mqtt.connected) {
    bMqtt.className = "badge badge-ok";
    bMqtt.textContent = `MQTT ${mqtt.host}: подключен`;
  } else {
    bMqtt.className = "badge badge-err";
    bMqtt.textContent = `MQTT: нет связи (${mqtt.last_error || "ожидание"})`;
  }

  const bOm = document.getElementById("badgeOm");
  if (st.om_online) {
    const fwTxt = om.fw_version ? `, ПО v${om.fw_version}` : "";
    bOm.className = "badge badge-ok";
    bOm.textContent = `ОМ-310 (ID 10${fwTxt}): на связи`;
  } else {
    bOm.className = "badge badge-warn";
    bOm.textContent = "ОМ-310: ожидание пакетов";
  }

  const bFault = document.getElementById("badgeFault");
  const alertFault = document.getElementById("alertFault");
  if (om.fault_present || (om.fault_texts && om.fault_texts.length > 0)) {
    bFault.className = "badge badge-err";
    bFault.textContent = "Авария активна";
    alertFault.className = "alert-box visible";
    const reasons = (om.fault_texts || []).join("; ") || `коды регистров: ${om.fault_reg_1}, ${om.fault_reg_2}`;
    alertFault.textContent = `ОМ-310 зафиксировал событие: ${reasons}.`;
  } else {
    bFault.className = "badge badge-ok";
    bFault.textContent = "Аварий нет";
    alertFault.className = "alert-box";
  }

  // Предупреждение, если rrS стоит в 0 и контактор кондиционеров KM2 обесточен
  const alertRrs = document.getElementById("alertRrs");
  if (st.om_online && om.extra_relay_mode === 0) {
    alertRrs.className = "alert-box warn visible";
    alertRrs.textContent =
      "Внимание: параметр rrS сейчас равен 0 (заводской режим сигнализации аварии). Из-за этого дополнительное реле К2 разомкнуто и контактор KM2 (5 кондиционеров 2 этажа) отключен. Нажмите зеленую кнопку профиля объекта 30 кВт ниже или установите rrS = 2.";
  } else if (st.om_online && !st.template_has_settings) {
    alertRrs.className = "alert-box warn visible";
    alertRrs.textContent =
      "Показания ОМ-310 идут, но на контроллере Wiren Board еще работает старый шаблон без каналов записи уставок set_*. Обновите файл config-novatek-om310.json на контроллере.";
  } else {
    alertRrs.className = "alert-box warn";
  }

  // Карточка мощности ввода
  const pKw = om.p_total_w !== null && om.p_total_w !== undefined ? om.p_total_w / 1000.0 : null;
  const pnn = om.pnn_kw || 30;
  const pct = pKw !== null ? Math.min(150, Math.round((pKw / pnn) * 100)) : 0;
  document.getElementById("kpiPower").textContent = pKw !== null ? `${fmt(pKw, 2)} кВт` : "-- кВт";
  document.getElementById("kpiPowerSub").textContent =
    `Выделенный лимит: ${pnn} кВт (загрузка ${pct}%), полная мощность: ${om.s_total_va ? fmt(om.s_total_va / 1000, 2) : "--"} кВА`;
  document.getElementById("badgeFreq").textContent = om.freq_hz ? `${fmt(om.freq_hz, 1)} Гц` : "-- Гц";

  const bar = document.getElementById("powerBarFill");
  bar.style.width = `${Math.min(100, pct)}%`;
  bar.className = "power-bar-fill" + (pct >= 95 ? " err" : pct >= 80 ? " warn" : "");

  // Карточка 1-й ступени: KM1 Печь сауны
  const bR1 = document.getElementById("badgeRelay1");
  if (om.load_relay_closed === 1) {
    bR1.className = "badge badge-ok";
    bR1.textContent = "ВКЛЮЧЕНО";
    document.getElementById("kpiRelay1").textContent = "Питание подано";
  } else if (om.load_relay_closed === 0) {
    bR1.className = "badge badge-err";
    bR1.textContent = "ОТКЛЮЧЕНО";
    document.getElementById("kpiRelay1").textContent = "Разгрузка 1-й очереди";
  } else {
    bR1.className = "badge";
    bR1.textContent = "Ожидание";
  }
  const p1fTxt = settings.set_p1f_pct ? `${settings.set_p1f_pct}% (${fmt((pnn * settings.set_p1f_pct) / 100, 1)} кВт)` : "--";
  const t1nTxt = settings.set_t1n_sec ? `${settings.set_t1n_sec} с` : "--";
  const t1fTxt = settings.set_t1f_min !== null && settings.set_t1f_min !== undefined ? `${settings.set_t1f_min} мин` : "--";
  document.getElementById("kpiRelay1Sub").textContent = `Отключение при ${p1fTxt}, задержка ${t1nTxt}, возврат через ${t1fTxt}`;

  // Карточка 2-й ступени: KM2 Кондиционеры
  const bR2 = document.getElementById("badgeRelay2");
  if (om.extra_relay_closed === 1) {
    bR2.className = "badge badge-ok";
    bR2.textContent = "ВКЛЮЧЕНО";
    document.getElementById("kpiRelay2").textContent = "Питание подано";
  } else if (om.extra_relay_closed === 0) {
    bR2.className = om.extra_relay_mode === 0 ? "badge badge-warn" : "badge badge-err";
    bR2.textContent = om.extra_relay_mode === 0 ? "ВЫКЛ (rrS=0)" : "ОТКЛЮЧЕНО";
    document.getElementById("kpiRelay2").textContent =
      om.extra_relay_mode === 0 ? "Ждет включения rrS = 2" : "Разгрузка 2-й очереди";
  } else {
    bR2.className = "badge";
    bR2.textContent = "Ожидание";
  }
  const p2fTxt = settings.set_p2f_pct ? `${settings.set_p2f_pct}% (${fmt((pnn * settings.set_p2f_pct) / 100, 1)} кВт)` : "--";
  const t2nTxt = settings.set_t2n_sec ? `${settings.set_t2n_sec} с` : "--";
  const t2fTxt = settings.set_t2f_min !== null && settings.set_t2f_min !== undefined ? `${settings.set_t2f_min} мин` : "--";
  document.getElementById("kpiRelay2Sub").textContent =
    `Отключение при ${p2fTxt}, задержка ${t2nTxt}, возврат через ${t2fTxt}`;

  // Линейные напряжения и таблица сравнения ДО и ПОСЛЕ стабилизаторов
  const ul = om.u_line || [];
  document.getElementById("lineVoltages").textContent =
    `Линейные со столба: L1-L2 ${fmt(ul[0], 0)} В, L2-L3 ${fmt(ul[1], 0)} В, L3-L1 ${fmt(ul[2], 0)} В`;

  const rows = [];
  for (let idx = 0; idx < 3; idx++) {
    const uIn = (om.u_phase || [])[idx];
    const uOut = (aft.u_phase || [])[idx];
    let diffTxt = "--";
    if (uIn !== null && uIn !== undefined && uOut !== null && uOut !== undefined) {
      const d = uOut - uIn;
      diffTxt = (d >= 0 ? "+" : "") + fmt(d, 0) + " В";
    }
    const iIn = (om.i_phase || [])[idx];
    const iOut = (aft.i_phase || [])[idx];
    const pIn = (om.p_phase_w || [])[idx];
    const pOut = (aft.p_phase_w || [])[idx];
    const pf = (om.pf_phase || [])[idx];

    rows.push(`
      <tr>
        <td class="val-mono">Фаза L${idx + 1}</td>
        <td class="val-mono ${uClass(uIn)}">${fmt(uIn, 0)} В</td>
        <td class="val-mono ${uClass(uOut)}">${fmt(uOut, 1)} В</td>
        <td class="val-mono">${diffTxt}</td>
        <td class="val-mono">${fmt(iIn, 1)} А</td>
        <td class="val-mono">${fmt(iOut, 1)} А</td>
        <td class="val-mono">${pIn !== null && pIn !== undefined ? fmt(pIn / 1000, 2) + " кВт" : "--"}</td>
        <td class="val-mono">${pOut !== null && pOut !== undefined ? fmt(pOut / 1000, 2) + " кВт" : "--"}</td>
        <td class="val-mono">${fmt(pf, 2)}</td>
      </tr>
    `);
  }
  document.getElementById("phaseCompareBody").innerHTML = rows.join("");

  syncInputsFromDevice(settings, false);
}

// Периодический опрос сервера панели каждые 2 секунды
async function pollState() {
  try {
    const resp = await fetch("./api/state", { cache: "no-store" });
    if (!resp.ok) return;
    const data = await resp.json();
    renderState(data);
  } catch (e) {
    // Тихий повтор на следующем цикле
  }
}

document.getElementById("btnSyncInputs").addEventListener("click", () => {
  if (latestState && latestState.settings) {
    syncInputsFromDevice(latestState.settings, true);
    showToast("Текущие значения из памяти ОМ-310 подставлены во все поля формы.");
  }
});

window.writeSingle = writeSingle;
window.saveAllEdited = saveAllEdited;
window.applyPreset = applyPreset;

pollState();
setInterval(pollState, 2000);
