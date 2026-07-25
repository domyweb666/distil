import { redirect } from "next/navigation";

// 首頁與筆記頁已合併：Capture 萬能輸入現在放在筆記清單最上方，
// 根路徑一律導到 /notes，避免兩頁內容重複。
export default function HomePage() {
  redirect("/notes");
}
