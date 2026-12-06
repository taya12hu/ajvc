import "./globals.css";
import Link from "next/link";
import type { ReactNode } from "react";

export const metadata = {
  title: "ajvc Portfolio Fact Book",
  description: "Cited, human-reviewed facts about ajvc portfolio companies",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>
        <header className="top">
          <span className="brand">ajvc Fact Book</span>
          <nav>
            <Link href="/">Portfolio</Link>
            <Link href="/review">Review queue</Link>
            <Link href="/ask">Ask</Link>
            <Link href="/audit">Audit log</Link>
          </nav>
        </header>
        <main>{children}</main>
      </body>
    </html>
  );
}
