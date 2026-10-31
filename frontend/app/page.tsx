"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { readLastPath } from "@/lib/shell";

// 首頁：自己重開（或殼層重開）時回上次停的頁；沒有紀錄就是收成——打開 app 先看今天長出了什麼。
export default function HomePage() {
  const router = useRouter();
  useEffect(() => {
    router.replace(readLastPath() ?? "/harvest");
  }, [router]);
  return null;
}
