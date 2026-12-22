import { readFile } from "node:fs/promises";
import assert from "node:assert/strict";
import { test } from "node:test";

const source = await readFile(new URL("../worker/src/schedule.js", import.meta.url), "utf8");
const { validScheduleSnapshot, schedulePage, scheduleDays } =
  await import("data:text/javascript;base64," + Buffer.from(source).toString("base64"));
const day = "2026-12-22";
const now = new Date(day + "T08:00:00Z");
const base = { date: day, time: "09:00", title: "Математика", room: "321", teacher: "Преподаватель", subgroup: 0 };
const snapshot = lesson => ({ hasElectiveCycles: true, roomOnly: true, from: day, through: day,
  groups: { m104: [lesson], m105: [], e207: [], ezhobad: [] } });
test("optional type validated and displayed on its own line", () => {
  const data = snapshot({ ...base, kind: "Лекция" });
  assert.equal(validScheduleSnapshot(data), true);
  assert.match(schedulePage(data, "m104", 0, 0, new Set(), day, x => x, now).text,
               /Математика<\/b>\nЛекция\nАудитория: 321/);
  assert.equal(scheduleDays(data, "m104", 0, 0, new Set(), now).find(x => x.date === day).lessons[0].kind, "Лекция");
  assert.equal(validScheduleSnapshot(snapshot(base)), true);
  assert.doesNotMatch(schedulePage(snapshot(base), "m104", 0, 0, new Set(), day, x => x, now).text, /undefined|Тип занятия/);
  for (const kind of [null, 1, "", " ", "Лекция\nСеминар", "x".repeat(81)]) {
    assert.equal(validScheduleSnapshot(snapshot({ ...base, kind })), false);
  }
});
test("Mini App renders type as plain text", async () => {
  const app = await readFile(new URL("../worker/public/app/app.js", import.meta.url), "utf8");
  const lessonCard = app.slice(app.indexOf("function lessonCard("), app.indexOf("function renderSchedule("));
  const card = new Function("element", lessonCard + "\nreturn lessonCard;")((tag, cls, ...children) => ({tag, cls, children}));
  const result = card({...base, kind: "Семинар"});
  assert.equal(result.children[1].children[1].children[0], "Семинар");
  assert.equal(card(base).children[1].children[1].children[0], "Аудитория: 321");
});
