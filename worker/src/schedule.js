export const SCHEDULE_GROUPS = { e207: "э207", ezhobad: "э204", m104: "м104", m105: "м105" };
export const SCHEDULE_KEY = "class-schedule";
export const ELECTIVES_LABEL = "Дисциплины по выбору";
const ELECTIVES_PER_PAGE = 10;

const moscowDate = new Intl.DateTimeFormat("sv-SE", { timeZone: "Europe/Moscow" });
const dayLabel = new Intl.DateTimeFormat("ru-RU", {
  weekday: "long", day: "numeric", month: "long", timeZone: "UTC",
});

export function validScheduleSnapshot(snapshot) {
  const date = /^\d{4}-\d{2}-\d{2}$/;
  const time = /^(?:[01]\d|2[0-3]):[0-5]\d$/;
  if (snapshot?.hasElectiveCycles !== true || typeof snapshot.from !== "string" ||
      typeof snapshot.through !== "string" || !date.test(snapshot.from) || !date.test(snapshot.through) ||
      snapshot.from > snapshot.through) return false;
  return Object.keys(SCHEDULE_GROUPS).every(key => {
    const lessons = snapshot.groups?.[key];
    return Array.isArray(lessons) && lessons.every(lesson =>
      lesson && typeof lesson.date === "string" && date.test(lesson.date) &&
      lesson.date >= snapshot.from && lesson.date <= snapshot.through &&
      typeof lesson.time === "string" && time.test(lesson.time) &&
      ["title", "teacher", "room"].every(field => typeof lesson[field] === "string" && lesson[field].length <= 240) &&
      lesson.title.trim() && [0, 1, 2].includes(lesson.subgroup) &&
      (lesson.kind === undefined || (typeof lesson.kind === "string" && lesson.kind.length <= 80 &&
        lesson.kind.trim() === lesson.kind && !!lesson.kind && !/[\r\n]/.test(lesson.kind))) &&
      (lesson.statistics === undefined || [1, 2].includes(lesson.statistics)) &&
      (lesson.elective === undefined || (typeof lesson.elective === "string" && /^[a-f0-9]{16}$/.test(lesson.elective))));
  });
}

export function subgroupKeyboard(key) {
  return { inline_keyboard: [
    [1, 2].map(n => ({ text: `Подгруппа ${n}`, callback_data: `classes:pick:${key}:${n}` })),
    [{ text: "Без выбора · показать обе", callback_data: `classes:pick:${key}:0` }],
  ] };
}

export function statisticsKeyboard(key) {
  return [
    [{ text: "Матстат · своя группа", callback_data: `classes:math:${key}:1` },
      { text: "п/пан", callback_data: `classes:math:${key}:2` }],
    [{ text: "Без выбора · показать оба варианта", callback_data: `classes:math:${key}:0` }],
  ];
}

export function electiveOptions(lessons) {
  return [...new Map(lessons.filter(lesson => lesson.elective)
    .map(lesson => [lesson.elective, lesson.title]))]
    .sort((a, b) => a[1].localeCompare(b[1], "ru") || a[0].localeCompare(b[0]))
    .map(([id, title]) => ({ id, title }));
}

export function electiveEditor(snapshot, key, selected, requestedPage, escape) {
  if (!snapshot?.hasElectiveCycles) return { text: "Список появится после обновления расписания." };
  const options = electiveOptions(snapshot.groups?.[key] || []);
  if (!options.length) return { text: "В текущей выгрузке для вашей группы нет дисциплин по выбору." };
  const last = Math.ceil(options.length / ELECTIVES_PER_PAGE) - 1;
  const page = Math.min(requestedPage, last);
  const first = page * ELECTIVES_PER_PAGE;
  const visible = options.slice(first, first + ELECTIVES_PER_PAGE);
  const choices = visible.map(({ id, title }, i) => [{
    text: `${selected.has(id) ? "✅" : "▫️"} ${first + i + 1}. ${title.slice(0, 60)}`,
    callback_data: `electives:toggle:${key}:${id}`,
  }]);
  const navigation = [];
  if (page > 0) navigation.push({ text: "‹ Сохранить и назад", callback_data: `electives:save:${key}:${page - 1}` });
  if (page < last) navigation.push({ text: "Сохранить и далее ›", callback_data: `electives:save:${key}:${page + 1}` });
  const names = visible.map(({ title }, i) => `${first + i + 1}. ${escape(title)}`).join("\n");
  return {
    text: `<b>${ELECTIVES_LABEL}</b>\n\nОтметьте свои предметы и нажмите «Сохранить».\n\n${names}`,
    markup: { inline_keyboard: [
      ...choices,
      ...(navigation.length ? [navigation] : []),
      [{ text: "Сохранить", callback_data: `electives:save:${key}` }],
    ] },
  };
}

export function scheduleDays(snapshot, key, subgroup, statistics, electives, now = new Date()) {
  const coverage = snapshot?.groups?.[key];
  const start = moscowDate.format(now);
  const byDate = new Map();
  for (const lesson of coverage || []) {
    if (!(!subgroup || !lesson.subgroup || lesson.subgroup === subgroup) ||
        !(!statistics || !lesson.statistics || lesson.statistics === statistics) ||
        (lesson.elective && !electives.has(lesson.elective))) continue;
    if (!byDate.has(lesson.date)) byDate.set(lesson.date, []);
    // В ранних выгрузках сектор A–E был записан перед номером аудитории.
    byDate.get(lesson.date).push(snapshot.roomOnly ? lesson : {
      ...lesson, room: lesson.room.replace(/^[A-E]-/i, ""),
    });
  }
  const monday = new Date(start + "T00:00:00Z");
  monday.setUTCDate(monday.getUTCDate() - (monday.getUTCDay() + 6) % 7);
  const first = monday.toISOString().slice(0, 10);
  const last = snapshot?.through || first;
  const count = Math.max(0, Math.round((Date.parse(last) - Date.parse(first)) / 86400000) + 1);
  return Array.from({ length: count }, (_, i) => {
    const date = new Date(first + "T00:00:00Z");
    date.setUTCDate(date.getUTCDate() + i);
    const iso = date.toISOString().slice(0, 10);
    return {
      date: iso,
      available: !!snapshot?.hasElectiveCycles && Array.isArray(coverage) &&
        iso >= snapshot.from && iso <= snapshot.through,
      lessons: byDate.get(iso) || [],
    };
  });
}

export function academicWeek(iso) {
  const date = new Date(iso + "T00:00:00Z");
  const year = date.getUTCMonth() >= 8 ? date.getUTCFullYear() : date.getUTCFullYear() - 1;
  const sep = new Date(Date.UTC(year, 8, 1));
  sep.setUTCDate(sep.getUTCDate() - (sep.getUTCDay() + 6) % 7);
  return Math.floor((date - sep) / 604800000) + 1;
}

export function schedulePage(snapshot, key, subgroup, statistics, electives, offset, escape, now = new Date()) {
  const days = scheduleDays(snapshot, key, subgroup, statistics, electives, now);
  const coverage = snapshot?.groups?.[key];
  const today = moscowDate.format(now);
  const last = Math.max(0, days.length - 1);
  const requested = typeof offset === "string" ? days.findIndex(day => day.date === offset) : offset == null ? days.findIndex(day => day.date === today) : offset;
  const index = Math.max(0, Math.min(last, requested));
  const selected = days[index];
  const nav = (step, label) => {
    const buttons = [];
    if (index - step >= 0) buttons.push({ text: "‹ " + label, callback_data: `classes:date:${key}:${days[index - step].date}` });
    if (index + step <= last) buttons.push({ text: label + " ›", callback_data: `classes:date:${key}:${days[index + step].date}` });
    return buttons.length ? [buttons] : [];
  };
  const keyboard = { inline_keyboard: [
    ...nav(7, "Неделя"),
    ...nav(1, "День"),
    [{ text: "📍 Сегодня", callback_data: `classes:today:${key}` }],
    subgroup === undefined ? subgroupKeyboard(key).inline_keyboard[0] :
      [{ text: "Подгруппа английского", callback_data: `classes:settings:${key}` }],
    ...(coverage?.some(lesson => lesson.statistics) ?
      (statistics === undefined ? statisticsKeyboard(key) :
        [[{ text: "Группа по матстату", callback_data: `classes:math-settings:${key}` }]]) : []),
    ...(coverage?.some(lesson => lesson.elective) ?
      [[{ text: ELECTIVES_LABEL, callback_data: `electives:open:${key}` }]] : []),
  ] };

  const heading = `<b>${SCHEDULE_GROUPS[key].toUpperCase()} · ${selected ? `Неделя ${academicWeek(selected.date)}\n${dayLabel.format(new Date(selected.date))}` : "Расписание"}</b>`;
  if (!snapshot?.hasElectiveCycles) return { text: heading + "\n\nРасписание ещё не загружено. Попробуйте позже.", keyboard };
  if (!selected?.available) return { text: heading + "\n\nНа эту дату нет данных официальной выгрузки.", keyboard };
  if (!selected.lessons.length) return { text: heading + "\n\nЗанятий нет.", keyboard };
  const visible = [selected];
  const pages = [];
  let page = heading;
  for (const day of visible) {
    for (const lesson of day.lessons) {
      const row = `<b>${escape(lesson.time)} · ${escape(lesson.title)}</b>` +
        (lesson.subgroup ? ` · подгруппа ${lesson.subgroup}` : "") +
        (lesson.statistics ? ` · ${lesson.statistics === 2 ? "п/пан" : "своя группа"}` : "") +
        (lesson.kind ? `\n${escape(lesson.kind)}` : "") +
        `\nАудитория: ${escape(lesson.room || "не указана")}\n${escape(lesson.teacher || "Преподаватель не указан")}`;
      let block = row;
      if (page.length + block.length + 2 > 3900 && page !== heading) {
        pages.push(page);
        page = heading;
        block = row;
      }
      page += "\n\n" + block;
    }
  }
  pages.push(page);
  return { text: pages.at(-1), previous: pages.slice(0, -1), keyboard };
}
