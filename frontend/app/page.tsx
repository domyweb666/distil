import { redirect } from "next/navigation";

// 首頁 = 收成：打開 app 先看今天長出了什麼。
export default function HomePage() {
  redirect("/harvest");
}
