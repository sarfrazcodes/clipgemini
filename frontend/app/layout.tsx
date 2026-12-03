import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "ClipGemini — Conversational Video Studio",
  description:
    "AI-powered conversational video editor. Turn raw footage into structured, exportable edits using natural language.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className="dark">
      <body className="min-h-screen bg-[#09090b] text-zinc-100 antialiased">
        {children}
      </body>
    </html>
  );
}
