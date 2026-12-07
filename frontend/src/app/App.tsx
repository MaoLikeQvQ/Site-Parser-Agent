import { ConfigProvider } from "antd";
import zhCN from "antd/locale/zh_CN";
import SiteAgentApp from "../features/site-agent/SiteAgentApp";

export default function App() {
  return (
    <ConfigProvider
      locale={zhCN}
      theme={{
        token: {
          colorPrimary: "#4263c8",
          colorText: "#273346",
          borderRadius: 6,
          controlHeight: 34,
          fontFamily:
            '-apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif',
        },
      }}
    >
      <SiteAgentApp />
    </ConfigProvider>
  );
}
