// 偶像生日（公开资料，2026-12-24 用两个来源核对：gameo.jp プロフィール一覧、シャニソン攻略 Wiki 誕生日）。
export const BIRTHDAYS = {
  櫻木真乃: "4/25", 風野灯織: "3/4", 八宮めぐる: "7/22", 月岡恋鐘: "2/25", 田中摩美々: "5/24", 白瀬咲耶: "6/27", 三峰結華: "1/16", 幽谷霧子: "9/23",
  小宮果穂: "7/29", 園田智代子: "2/24", 西城樹里: "11/26", 杜野凛世: "10/19", 有栖川夏葉: "8/16", 大崎甘奈: "12/25", 大崎甜花: "12/25", 桑山千雪: "4/18",
  芹沢あさひ: "1/4", 黛冬優子: "12/4", 和泉愛依: "8/2", 浅倉透: "5/4", 樋口円香: "10/27", 福丸小糸: "11/11", 市川雛菜: "3/17",
  七草にちか: "7/26", 緋田美琴: "9/8", 斑鳩ルカ: "1/31", 鈴木羽那: "10/2", 郁田はるき: "4/5",
};
/** 最近的下一个生日（日本日期）：{ idols, date: "12/25", days }，当天 days 为 0。 */
export function nextBirthday(now = new Date()) {
  const jst = new Date(now.getTime() + 9 * 3600e3), today = Date.UTC(jst.getUTCFullYear(), jst.getUTCMonth(), jst.getUTCDate());
  let best = null;
  for (const [idol, date] of Object.entries(BIRTHDAYS)) {
    const [m, d] = date.split("/").map(Number);
    let at = Date.UTC(jst.getUTCFullYear(), m - 1, d);
    if (at < today) at = Date.UTC(jst.getUTCFullYear() + 1, m - 1, d);
    const days = Math.round((at - today) / 86400e3);
    if (!best || days < best.days) best = { idols: [idol], date, days };
    else if (days === best.days) best.idols.push(idol);
  }
  return best;
}
export const daysLeft = (n) => (n === 0 ? "今天" : n === 1 ? "明天" : `${n} 天后`);
