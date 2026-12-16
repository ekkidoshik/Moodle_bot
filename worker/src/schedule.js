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
  return Array.from({ length: 7 }, (_, i) => {
    const date = new Date(start + "T00:00:00Z");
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

export function schedulePage(snapshot, key, subgroup, statistics, electives, offset, escape, now = new Date()) {
  const days = scheduleDays(snapshot, key, subgroup, statistics, electives, now);
  const { date, available, lessons: rows } = days[offset];
  const coverage = snapshot?.groups?.[key];
  const buttons = [];
  if (offset > 0) buttons.push({ text: "‹ День", callback_data: `classes:day:${key}:${offset - 1}` });
  if (offset < days.length - 1) buttons.push({ text: "День ›", callback_data: `classes:day:${key}:${offset + 1}` });
  const keyboard = { inline_keyboard: [
    buttons,
    subgroup === undefined ? subgroupKeyboard(key).inline_keyboard[0] :
      [{ text: "Подгруппа английского", callback_data: `classes:settings:${key}` }],
    ...(coverage?.some(lesson => lesson.statistics) ?
      (statistics === undefined ? statisticsKeyboard(key) :
        [[{ text: "Группа по матстату", callback_data: `classes:math-settings:${key}` }]]) : []),
    ...(coverage?.some(lesson => lesson.elective) ?
      [[{ text: ELECTIVES_LABEL, callback_data: `electives:open:${key}` }]] : []),
  ] };

  const heading = `<b>${SCHEDULE_GROUPS[key].toUpperCase()} · ${dayLabel.format(new Date(date))}</b>`;
  if (!snapshot?.hasElectiveCycles) return { text: heading + "\n\nРасписание ещё не загружено. Попробуйте позже.", keyboard };
  if (!available) {
    return { text: heading + "\n\nНа эту дату нет данных официальной выгрузки.", keyboard };
  }

  const lessons = rows.map(lesson =>
    `<b>${escape(lesson.time)} · ${escape(lesson.title)}</b>` +
    (lesson.subgroup ? ` · подгруппа ${lesson.subgroup}` : "") +
    (lesson.statistics ? ` · ${lesson.statistics === 2 ? "п/пан" : "своя группа"}` : "") +
    `\nАудитория: ${escape(lesson.room || "не указана")}\n${escape(lesson.teacher || "Преподаватель не указан")}`);
  const pages = [];
  let page = heading;
  for (const lesson of lessons) {
    if (page !== heading && page.length + lesson.length + 2 > 4000) {
      pages.push(page);
      page = heading;
    }
    page += "\n\n" + lesson;
  }
  if (!lessons.length) page += "\n\nЗанятий нет.";
  pages.push(page);
  return { text: pages.at(-1), previous: pages.slice(0, -1), keyboard };
}
