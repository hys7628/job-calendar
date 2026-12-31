const ROLES = ["구매", "SCM", "해외영업"];
const SHORT = { 구매: "구매", SCM: "SCM", 해외영업: "해외" };
const CLOSE = { dated: "마감일 있음", until_filled: "채용 시 마감", always: "상시 채용", rolling: "수시 채용", unknown: "마감일 미상" };
const CAREERS = ["신입", "경력", "신입·경력", "경력 무관"];
const HOSTS = { jasoseol: "jasoseol.com", saramin: "saramin.co.kr", jobkorea: "jobkorea.co.kr", peoplenjob: "peoplenjob.com" };

const $ = (selector) => document.querySelector(selector);
const panel = $("#panel");
const filters = $("#filters");
let postings = [];
let sources = [];
const holidays = {};
let returnFocus = null;

/* 화면 조각. 공고 내용은 외부 글이므로 항상 텍스트로만 넣는다. */
function h(tag, props = {}, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else el.setAttribute(key, value === true ? "" : value);
  }
  el.append(...children.flat(Infinity).filter((child) => child !== null && child !== undefined && child !== false));
  return el;
}
function icon(name, extra = "") {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("class", `i ${extra}`);
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  use.setAttribute("href", `#i-${name}`);
  svg.append(use);
  return svg;
}
const badges = (roles, short) =>
  h("span", { class: "badges" }, roles.map((role) => h("span", { class: "badge", "data-role": role }, short ? SHORT[role] : role)));

/* 날짜. 모두 한국 날짜 "YYYY-MM-DD"로 다룬다. */
const today = () => new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Seoul" }).format(new Date());
const iso = (y, m, d) => `${y}-${String(m).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
const localIso = (date) => iso(date.getFullYear(), date.getMonth() + 1, date.getDate());
const dayNumber = (day) => Date.parse(`${day}T00:00:00Z`) / 864e5;
function longDate(day) {
  const [, m, d] = day.split("-").map(Number);
  return `${m}월 ${d}일 (${"일월화수목금토"[new Date(`${day}T00:00:00Z`).getUTCDay()]})`;
}
function isPast(posting) {
  if (posting.closed_at) return true;
  if (!posting.deadline_on) return false;
  if (posting.deadline_time) return Date.now() > Date.parse(`${posting.deadline_on}T${posting.deadline_time}:00+09:00`);
  return posting.deadline_on < today();
}
function remaining(posting) {
  if (!posting.deadline_on) return "";
  if (isPast(posting)) return "마감됨";
  const days = dayNumber(posting.deadline_on) - dayNumber(today());
  return days === 0 ? "오늘 마감" : `${days}일 남음`;
}

async function api(path, method = "GET", body) {
  let response;
  try {
    response = await fetch(path, {
      method,
      headers: body ? { "Content-Type": "application/json" } : {},
      body: body && JSON.stringify(body),
    });
  } catch {
    throw { message: "서버에 연결할 수 없습니다. 서버가 실행 중인지 확인해 주세요." };
  }
  if (response.status === 204) return null;
  const data = await response.json().catch(() => ({}));
  if (response.ok) return data;
  if (Array.isArray(data.detail)) {
    const first = data.detail[0];
    const ours = first.type === "value_error";
    throw { message: ours ? first.msg.replace(/^Value error, /, "") : "입력한 내용을 확인해 주세요.", field: first.loc[1] };
  }
  throw data.detail?.message ? data.detail : { message: "처리하지 못했습니다. 잠시 후 다시 시도해 주세요." };
}

/* 필터. 지역은 "서울 강남구"의 첫 단어로 고른다. */
const area = (p) => p.region?.split(" ")[0];
function visible() {
  const form = new FormData(filters);
  const roles = form.getAll("role");
  const [status, source, career, region] = ["status", "source", "career", "region"].map((name) => form.get(name));
  const company = form.get("company").replace(/\s/g, "").toLowerCase();
  return postings.filter((p) =>
    p.roles.some((role) => roles.includes(role)) &&
    (status === "hidden" ? p.hidden : !p.hidden) &&
    (status !== "todo" || !p.applied) &&
    (status !== "starred" || p.starred) &&
    (status !== "applied" || p.applied) &&
    (!source || p.links.some((link) => link.source === source)) &&
    (!career || (career === "unknown" ? !p.career : p.career === career)) &&
    (!region || (region === "unknown" ? !p.region : area(p) === region)) &&
    (!company || p.company.replace(/\s/g, "").toLowerCase().includes(company)));
}
function isFiltered() {
  const form = new FormData(filters);
  return form.getAll("role").length < 3 || ["status", "source", "career", "region", "company"].some((name) => form.get(name));
}

/* 달력 */
const calendar = new FullCalendar.Calendar($("#calendar"), {
  locale: "ko",
  initialView: "dayGridMonth",
  initialDate: today(),
  now: today,
  headerToolbar: false,
  height: "100%",
  expandRows: true,
  fixedWeekCount: false,
  dayMaxEvents: 2,
  eventInteractive: true,
  eventOrder: "rank,title",
  dayHeaderContent: ({ date }) => "일월화수목금토"[date.getDay()],
  dayCellClassNames: ({ date }) => (holidayName(date) ? ["is-holiday"] : []),
  dayCellContent,
  eventContent: ({ event }) => ({ domNodes: [chip(event.extendedProps.posting)] }),
  eventDidMount: ({ el, event }) => el.setAttribute("aria-label", describe(event.extendedProps.posting)),
  eventClick: ({ event, jsEvent }) => { jsEvent.preventDefault(); showDetail(event.extendedProps.posting.id, jsEvent); },
  dateClick: ({ dateStr, jsEvent }) => showDay(dateStr, jsEvent),
  moreLinkContent: ({ num }) => ({ domNodes: [h("span", { class: "plus" }, "+"), h("span", {}, String(num)), h("span", { class: "unit" }, "건 더")] }),
  moreLinkHint: (num) => `공고 ${num}건 더 보기`,
  moreLinkClick: ({ date, jsEvent }) => { showDay(localIso(date), jsEvent); return true; },
  datesSet: () => { drawMonth(); requestAnimationFrame(fitEvents); },
});
/* 칸 높이에 들어가는 만큼 공고를 보여주고, 나머지는 날짜 옆 "N건 더"로 알린다. */
function fitEvents() {
  const cell = document.querySelector("#calendar .fc-daygrid-day");
  if (!cell) return;
  const count = Math.max(1, Math.floor((cell.clientHeight - 33) / 21));
  if (count !== calendar.getOption("dayMaxEvents")) calendar.setOption("dayMaxEvents", count);
}
const holidayName = (date) => holidays[date.getFullYear()]?.[localIso(date)];
function dayCellContent({ date }) {
  const name = holidayName(date);
  return { domNodes: [h("span", { class: "date" }, String(date.getDate())), name ? h("span", { class: "holiday-name" }, name) : ""].filter(Boolean) };
}
function chip(posting) {
  const state = `${posting.applied ? " done" : ""}${isPast(posting) ? " past" : ""}`;
  return h("div", { class: `chip${state}`, "data-role": posting.roles[0] },
    badges(posting.roles, true),
    posting.applied ? icon("check") : posting.starred && icon("star", "star"),
    h("span", { class: "name" }, posting.company));
}
function describe(p) {
  return [p.company, p.title, p.roles.join(", "), p.deadline_on && `${longDate(p.deadline_on)} 마감`, p.applied && "지원 완료", p.starred && "관심"].filter(Boolean).join(", ");
}

async function loadHolidays(years) {
  const missing = [...new Set(years)].filter((year) => !(year in holidays));
  if (!missing.length) return;
  await Promise.all(missing.map(async (year) => {
    holidays[year] = {};
    try { holidays[year] = await api(`/api/holidays/${year}`); } catch { delete holidays[year]; }
  }));
  calendar.setOption("dayCellContent", (arg) => dayCellContent(arg));
  calendar.setOption("dayCellClassNames", ({ date }) => (holidayName(date) ? ["is-holiday"] : []));
  drawMonth();
}
function drawMonth() {
  const current = calendar.view.currentStart;
  const [y, m] = [current.getFullYear(), current.getMonth() + 1];
  $("#month-title .num").textContent = m;
  $("#month-title .sub").replaceChildren("월", h("br"), `${y}년`);
  $("#month-title").setAttribute("aria-label", `${y}년 ${m}월`);
  $("#today").hidden = today().startsWith(iso(y, m, 1).slice(0, 7));
  const due = new Set(visible().map((p) => p.deadline_on));
  drawMini($("#prev"), new Date(y, m - 2, 1), "left", due);
  drawMini($("#next"), new Date(y, m, 1), "right", due);
  loadHolidays([y, new Date(y, m - 2, 1).getFullYear(), new Date(y, m, 1).getFullYear()]);
}
function drawMini(button, first, arrow, due) {
  const [y, m] = [first.getFullYear(), first.getMonth() + 1];
  const days = Array.from({ length: new Date(y, m, 0).getDate() }, (_, i) => i + 1);
  const count = days.filter((d) => due.has(iso(y, m, d))).length;
  const label = h("span", {}, `${m}월`);
  button.setAttribute("aria-label", `${y}년 ${m}월로 이동${count ? `, 마감 있는 날 ${count}일` : ""}`);
  button.replaceChildren(
    h("strong", {}, arrow === "left" ? [icon("left"), label] : [label, icon("right")]),
    h("span", { class: "days", "aria-hidden": "true" }, days.map((d) => {
      const weekday = new Date(y, m - 1, d).getDay();
      const red = weekday === 0 || holidays[y]?.[iso(y, m, d)];
      const cell = h("span", { class: `${red ? "sun" : weekday === 6 ? "sat" : ""}${due.has(iso(y, m, d)) ? " due" : ""}` }, String(d));
      if (d === 1) cell.style.gridColumnStart = weekday + 1;
      return cell;
    })));
}

/* 그리기 */
function draw() {
  const shown = visible();
  calendar.batchRendering(() => {
    calendar.removeAllEvents();
    for (const p of shown) {
      if (p.deadline_on) calendar.addEvent({ id: String(p.id), title: p.company, start: p.deadline_on, allDay: true, rank: p.applied ? 2 : p.starred ? 0 : 1, posting: p });
    }
  });
  drawMonth();
  drawList(shown);
  drawUndated(shown.filter((p) => !p.deadline_on));
  $("#reset").hidden = !isFiltered();
  filters.querySelectorAll("select").forEach((select) => select.classList.toggle("on", Boolean(select.value)));
}
function drawUndated(items) {
  $("#undated-list").replaceChildren(...(items.length
    ? items.map(item)
    : [h("p", { class: "hint" }, !postings.length
      ? "날짜를 누르거나 ‘공고 추가’로 첫 공고를 등록해 보세요. 상시·수시 채용처럼 마감일이 없는 공고는 여기에 모입니다."
      : isFiltered() ? "조건에 맞는 공고가 없습니다." : "상시·수시 채용처럼 마감일이 없는 공고가 여기에 모입니다.")]));
}
function item(p) {
  return h("button", { type: "button", class: "item", onclick: (event) => showDetail(p.id, event) },
    h("span", { class: "badges" }, badges(p.roles), stateMark(p)),
    h("b", {}, p.company),
    h("span", {}, p.title),
    h("small", {}, [p.deadline_on ? remaining(p) : CLOSE[p.close_type], p.links.map((l) => l.source_name).join(", ")].filter(Boolean).join(" · ")));
}
const stateMark = (p) =>
  p.applied ? h("span", { class: "state" }, icon("check"), "지원 완료")
    : p.starred ? h("span", { class: "state" }, icon("star", "star"), "관심") : null;

function drawList(items) {
  if (!items.length) {
    $("#list-view").replaceChildren(h("div", { class: "empty" },
      h("b", {}, postings.length ? "조건에 맞는 공고가 없습니다" : "아직 등록된 공고가 없습니다"),
      postings.length
        ? h("button", { type: "button", class: "text-btn", onclick: () => filters.reset() }, "필터 지우기")
        : h("button", { type: "button", class: "btn", onclick: (event) => showForm({}, event) }, icon("plus"), "공고 추가")));
    return;
  }
  const order = (p) => (isPast(p) ? 2 : p.deadline_on ? 0 : 1);
  const sorted = [...items].sort((a, b) => order(a) - order(b) ||
    (order(a) === 2 ? -1 : 1) * (a.deadline_on ?? "").localeCompare(b.deadline_on ?? ""));
  $("#list-view").replaceChildren(h("table", { class: "jobs" },
    h("thead", {}, h("tr", {}, ["마감", "직무", "공고", "경력", "지역", "사이트", "상태"].map((name) => h("th", { scope: "col" }, name)))),
    h("tbody", {}, sorted.map((p) => h("tr", { "data-id": p.id, class: isPast(p) && "is-past", onclick: (event) => showDetail(p.id, event) },
      h("td", { class: "due-cell" }, p.deadline_on ? [longDate(p.deadline_on), h("small", {}, remaining(p))] : CLOSE[p.close_type]),
      h("td", {}, badges(p.roles)),
      h("td", {}, h("button", { type: "button", class: "open" }, p.company), h("small", {}, p.title)),
      h("td", {}, p.career ?? ""), h("td", {}, p.region ?? ""),
      h("td", {}, p.links.map((l) => l.source_name).join(", ")),
      h("td", {}, stateMark(p) ?? ""))))));
}
function drawSources() {
  $("#sources").replaceChildren(...sources.map((s) => {
    const when = s.last_success_at && new Date(s.last_success_at).toLocaleString("ko-KR", { timeZone: "Asia/Seoul", month: "numeric", day: "numeric", hour: "numeric", minute: "2-digit" });
    const text = s.mode === "manual" ? "직접 추가"
      : s.last_error ? `수집 실패: ${s.last_error}${when ? ` (마지막 성공 ${when})` : ""}`
        : `${s.mode === "mail" ? "추천 메일에서 자동 추가" : "자동 수집"}${when ? `, ${when} 확인` : " 준비 중"}`;
    return h("div", { class: s.last_error && "bad" }, h("b", {}, s.name), " ", h("span", {}, text));
  }));
  fillSelect(filters.elements.source, sources.map((s) => [s.source, s.name]));
}
function fillSelect(select, options) {
  const value = select.value;
  select.replaceChildren(select.options[0], ...options.map(([key, name]) => h("option", { value: key }, name)));
  select.value = options.some(([key]) => key === value) ? value : "";
}
async function refresh() {
  ({ postings, sources } = await api("/api/postings"));
  const regions = [...new Set(postings.map(area).filter(Boolean))].sort((a, b) => a.localeCompare(b, "ko"));
  fillSelect(filters.elements.region, [...regions.map((r) => [r, r]), ["unknown", "지역 미상"]]);
  drawSources();
  draw();
}

/* 옆 칸 패널. 키보드로 열면 움직임 없이 바로 보인다. */
function openPanel(title, content, event) {
  if (panel.hidden) returnFocus = document.activeElement;
  panel.classList.toggle("instant", !panel.hidden || (event && event.detail === 0));
  panel.replaceChildren(
    h("div", { class: "panel-head" }, h("h2", { id: "panel-title" }, title),
      h("button", { type: "button", class: "close", "aria-label": "닫기", onclick: closePanel }, icon("close"))),
    ...content);
  panel.hidden = false;
  $("#undated").inert = true;
  $("#undated").style.visibility = "hidden";
  panel.scrollTop = 0;
  panel.focus({ preventScroll: true });
}
function closePanel() {
  panel.hidden = true;
  $("#undated").inert = false;
  $("#undated").style.visibility = "";
  if (returnFocus?.isConnected) returnFocus.focus({ preventScroll: true });
}

function showDay(day, event) {
  const items = visible().filter((p) => p.deadline_on === day);
  const name = holidays[day.slice(0, 4)]?.[day];
  openPanel(`${longDate(day)} 마감${items.length ? ` ${items.length}건` : ""}`, [
    name && h("p", { class: "hint" }, name),
    items.length ? h("div", {}, items.map(item)) : h("p", { class: "hint" }, isFiltered() ? "조건에 맞는 공고가 없습니다." : "이날 마감하는 공고가 없습니다."),
    h("div", { class: "actions" }, h("button", { type: "button", class: "btn quiet wide", onclick: (e) => showForm({ deadline_on: day }, e) }, icon("plus"), "이날 마감 공고 추가")),
  ].filter(Boolean), event);
}

function showDetail(id, event) {
  const p = postings.find((posting) => posting.links.some((link) => link.id === id));
  if (!p) return closePanel();
  const toggle = (flag, name, iconName, wide) => h("button", {
    type: "button", class: `btn quiet${wide ? " wide" : ""}`, "aria-pressed": String(p[flag]), "data-flag": flag,
    onclick: () => run(async () => {
      await api(`/api/postings/${p.id}/flags`, "PATCH", { [flag]: !p[flag] });
      await refresh();
      if (flag === "hidden" && !p.hidden) {
        closePanel();
        toast("공고를 숨겼습니다.", "되돌리기", async () => { await api(`/api/postings/${p.id}/flags`, "PATCH", { hidden: false }); await refresh(); });
      } else {
        showDetail(p.id);
        panel.querySelector(`[data-flag=${flag}]`)?.focus();
      }
    }),
  }, icon(iconName, iconName === "star" ? "star" : ""), name);
  const facts = [["경력", p.career ?? "미상"], ["지역", p.region ?? "미상"], ...(p.posted_on ? [["게시일", longDate(p.posted_on)]] : [])];
  openPanel(p.title, [
    h("p", { class: "company" }, p.company),
    badges(p.roles),
    p.needs_review && h("p", { class: "review" }, "직무 분류를 확인해 주세요. 제목만으로는 확실하지 않습니다."),
    h("div", { class: "deadline" }, p.deadline_on
      ? [h("b", {}, `${longDate(p.deadline_on)}${p.deadline_time ? ` ${p.deadline_time}` : ""}`), `${remaining(p)}${p.deadline_time ? "" : ", 마감 시각 미상"}`]
      : h("b", {}, CLOSE[p.close_type])),
    h("dl", { class: "facts" }, facts.map(([name, value]) => [h("dt", {}, name), h("dd", {}, value)])),
    h("div", { class: "actions" },
      toggle("applied", "지원 완료", "check", true),
      toggle("starred", "관심", "star"),
      toggle("hidden", p.hidden ? "숨김 해제" : "숨기기", "hide")),
    ...p.links.map((link) => h("div", { class: "origin" },
      h("a", { href: link.url, target: "_blank", rel: "noopener noreferrer" }, `${link.source_name}에서 보기`, icon("out")),
      link.origin === "manual" && [
        h("button", { type: "button", class: "text-btn", "aria-label": `${link.source_name} 공고 수정`, onclick: (e) => showForm(link, e) }, "수정"),
        h("button", { type: "button", class: "text-btn danger", "aria-label": `${link.source_name} 공고 삭제`, onclick: () => remove(link) }, "삭제"),
      ])),
  ].filter(Boolean), event);
}
const remove = (link) => run(async () => {
  await api(`/api/postings/${link.id}`, "DELETE");
  await refresh();
  closePanel();
  toast("공고를 삭제했습니다.", "되돌리기", async () => { await api(`/api/postings/${link.id}/restore`, "POST"); await refresh(); });
});

/* 추가·수정 */
function showForm(initial = {}, event) {
  const editing = Boolean(initial.id);
  const field = (name, label, control, optional) => {
    control.id = `f-${name}`; control.name = name;
    return h("div", { class: "field" }, h("label", { for: control.id }, label, optional && h("em", {}, " (선택)")), control);
  };
  const input = (type, props) => h("input", { type, autocomplete: "off", ...props });
  const select = (options, value) => {
    const el = h("select", {}, options.map(([key, name]) => h("option", { value: key }, name)));
    el.value = value ?? "";
    return el;
  };
  const url = input("url", { required: true, placeholder: "https://", value: initial.url });
  const source = select([["", "선택"], ...sources.map((s) => [s.source, s.name])], initial.source);
  source.required = true;
  const title = input("text", { required: true, maxlength: 200, value: initial.title });
  const closeType = select(Object.entries(CLOSE), initial.close_type ?? "dated");
  const day = input("date", { value: initial.deadline_on, max: "2100-12-31" });
  const time = input("time", { value: initial.deadline_time });
  const roles = h("fieldset", { class: "field" }, h("legend", {}, "직무"),
    h("div", { class: "roles" }, ROLES.map((role) => h("label", { class: "role", "data-role": role },
      h("input", { type: "checkbox", name: "roles", value: role, checked: initial.roles?.includes(role) }), h("span", {}, role)))));
  const deadline = h("div", { class: "pair" }, field("deadline_on", "마감일", day), field("deadline_time", "마감 시각", time, true));
  const error = h("p", { class: "error", role: "alert", hidden: true });
  const save = h("button", { type: "submit", class: "btn" }, editing ? "수정 저장" : "공고 추가");

  const syncDeadline = () => { deadline.hidden = closeType.value !== "dated"; day.required = !deadline.hidden; };
  closeType.addEventListener("change", syncDeadline);
  syncDeadline();
  url.addEventListener("input", () => {
    let host = "";
    try { host = new URL(url.value).hostname; } catch { return; }
    const found = Object.keys(HOSTS).find((key) => host === HOSTS[key] || host.endsWith(`.${HOSTS[key]}`));
    if (found) source.value = found;
  });
  let picked = editing;
  roles.addEventListener("change", () => { picked = true; });
  title.addEventListener("change", async () => {
    if (picked || !title.value.trim()) return;
    const result = await api("/api/classify", "POST", { title: title.value }).catch(() => null);
    if (result && !picked) roles.querySelectorAll("input").forEach((box) => { box.checked = result.roles.includes(box.value); });
  });

  /* 붙여 넣은 글로 빈칸을 채운다. 사용자가 직접 적은 값은 바꾸지 않는다. */
  const pasted = h("textarea", { rows: 2, placeholder: "공고 화면에서 복사한 글을 붙여 넣으면 아래 칸을 채웁니다" });
  const pasteNote = h("p", { class: "note", role: "status", hidden: true });
  let links = [];
  let pasteTimer;
  const filled = new Map();
  pasted.addEventListener("paste", (event) => {
    const page = new DOMParser().parseFromString(event.clipboardData.getData("text/html"), "text/html");
    links = [...page.querySelectorAll("a[href^=http]")]
      .filter((a) => a.href.length <= 2000 && Object.values(HOSTS).some((host) => a.hostname === host || a.hostname.endsWith(`.${host}`)))
      .slice(0, 300).map((a) => ({ url: a.href, text: a.textContent.trim().slice(0, 500) }));
  });
  pasted.addEventListener("input", (event) => {
    event.stopPropagation();
    clearTimeout(pasteTimer);
    pasteTimer = setTimeout(() => run(fillFromPaste), 300);
  });
  async function fillFromPaste() {
    if (!pasted.value.trim()) { pasteNote.hidden = true; links = []; return; }
    const found = await api("/api/parse", "POST", { text: pasted.value.slice(0, 50000), links });
    if (!form.isConnected) return;
    const names = { url: "공고 주소", source: "사이트", company: "회사", title: "공고 제목", close_type: "마감 방식", deadline_on: "마감일", deadline_time: "마감 시각", career: "경력", region: "지역" };
    for (const name of Object.keys(names)) {
      const field = form.elements[name];
      const untouched = field.value === (filled.get(name) ?? (name === "close_type" ? "dated" : name === "deadline_on" ? initial.deadline_on ?? "" : ""));
      if (!untouched) continue;
      field.value = found[name] ?? (name === "close_type" ? "dated" : name === "deadline_on" ? initial.deadline_on ?? "" : "");
      filled.set(name, field.value);
    }
    if (!picked) roles.querySelectorAll("input").forEach((box) => { box.checked = (found.roles ?? []).includes(box.value); });
    syncDeadline();
    const needed = ["url", "source", "company", "title", ...(closeType.value === "dated" ? ["deadline_on"] : [])].filter((name) => !form.elements[name].value).map((name) => names[name]);
    if (!roles.querySelector(":checked")) needed.push("직무");
    pasteNote.textContent = needed.length ? `직접 채워 주세요: ${needed.join(", ")}. 나머지도 맞는지 확인해 주세요.` : "모두 채웠습니다. 맞는지 확인한 뒤 추가해 주세요.";
    pasteNote.hidden = false;
  }

  const form = h("form", { class: "form" },
    !editing && h("div", {}, field("pasted", "공고 글 붙여넣기", pasted, true), pasteNote),
    field("url", "공고 주소", url),
    h("div", { class: "pair" }, field("source", "사이트", source),
      field("company", "회사", input("text", { required: true, maxlength: 200, value: initial.company }))),
    field("title", "공고 제목", title), roles,
    field("close_type", "마감 방식", closeType), deadline,
    h("div", { class: "pair" },
      field("career", "경력", select([["", "미상"], ...CAREERS.map((c) => [c, c])], initial.career), true),
      field("region", "지역", input("text", { maxlength: 200, value: initial.region, placeholder: "예: 서울" }), true)),
    error,
    h("div", { class: "form-end" }, save,
      h("button", { type: "button", class: "btn quiet", onclick: () => (editing ? showDetail(initial.id) : closePanel()) }, "취소")));
  form.addEventListener("input", () => { error.hidden = true; form.querySelectorAll("[aria-invalid]").forEach((el) => el.removeAttribute("aria-invalid")); });
  form.addEventListener("submit", async (submit) => {
    submit.preventDefault();
    const data = new FormData(form);
    const body = Object.fromEntries(["url", "source", "company", "title", "close_type", "deadline_on", "deadline_time", "career", "region"]
      .map((name) => [name, data.get(name)?.trim() || null]));
    body.roles = data.getAll("roles");
    save.disabled = true;
    try {
      const { id } = await api(editing ? `/api/postings/${initial.id}` : "/api/postings", editing ? "PUT" : "POST", body);
      await refresh();
      if (body.deadline_on && body.close_type === "dated") calendar.gotoDate(body.deadline_on);
      showDetail(id);
      toast(editing ? "공고를 수정했습니다." : "공고를 추가했습니다.");
    } catch (problem) {
      error.replaceChildren(problem.message ?? "저장하지 못했습니다. 다시 시도해 주세요.");
      if (problem.id) error.append(" ", h("button", { type: "button", class: "text-btn", onclick: (e) => showDetail(problem.id, e) }, "등록된 공고 보기"));
      error.hidden = false;
      const bad = form.elements[problem.field];
      if (bad instanceof HTMLElement) { bad.setAttribute("aria-invalid", "true"); bad.focus(); }
    } finally {
      save.disabled = false;
    }
  });
  openPanel(editing ? "공고 수정" : "공고 추가", [form], event);
  (editing ? url : pasted).focus({ preventScroll: true });
}

/* 짧은 알림 */
let toastTimer;
function toast(message, action, onAction) {
  const el = $("#toast");
  clearTimeout(toastTimer);
  const hide = () => el.classList.remove("on");
  el.replaceChildren(h("span", {}, message),
    ...(action ? [h("button", { type: "button", class: "text-btn", onclick: () => { hide(); run(onAction); } }, action)] : []));
  el.classList.add("on");
  toastTimer = setTimeout(hide, action ? 8000 : 3000);
}
async function run(task) {
  try { await task(); } catch (problem) { toast(problem.message ?? "처리하지 못했습니다. 새로고침해 주세요."); }
}

/* 연결 */
$("#prev").addEventListener("click", () => calendar.prev());
$("#next").addEventListener("click", () => calendar.next());
$("#today").addEventListener("click", () => calendar.gotoDate(today()));
$("#add").addEventListener("click", (event) => showForm({}, event));
filters.addEventListener("input", draw);
filters.addEventListener("submit", (event) => event.preventDefault());
filters.addEventListener("reset", () => setTimeout(draw));
document.querySelectorAll(".views button").forEach((button) => button.addEventListener("click", () => {
  const view = button.dataset.view;
  document.querySelectorAll(".views button").forEach((b) => b.setAttribute("aria-pressed", String(b === button)));
  $("#calendar-view").hidden = view !== "calendar";
  $("#list-view").hidden = view !== "list";
  if (view === "calendar") calendar.updateSize();
}));
document.addEventListener("keydown", (event) => { if (event.key === "Escape" && !panel.hidden) closePanel(); });

await document.fonts.ready;
calendar.render();
new ResizeObserver(() => requestAnimationFrame(fitEvents)).observe($("#calendar"));
run(refresh);
