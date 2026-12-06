import type { Metadata } from "next";
import "./theme.css";

export const metadata: Metadata = {
  title: "Documentation | Paykit",
  description: "Paykit explanations and integration tutorials.",
  alternates: { canonical: "/docs" },
  robots: { index: false, follow: true },
  openGraph: { title: "Paykit Docs", url: "/docs", description: "Paykit explanations and integration tutorials." },
  twitter: { card: "summary", title: "Paykit Docs", description: "Paykit explanations and integration tutorials." },
};

export default function DocumentationLayout({ children }: { children: React.ReactNode }) {
  return <div data-paykit-docs="">{children}</div>;
}
