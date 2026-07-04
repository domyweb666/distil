/** @type {import('next').NextConfig} */
const nextConfig = {
  async redirects() {
    // 缺漏/矛盾/抽象連結 三頁已合併成 /discoveries（AI 發現）
    return [
      { source: "/gaps", destination: "/discoveries?tab=gap", permanent: false },
      { source: "/contradictions", destination: "/discoveries?tab=contradiction", permanent: false },
      { source: "/insights", destination: "/discoveries?tab=insight", permanent: false },
    ];
  },
};

export default nextConfig;
