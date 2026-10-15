import type { Metadata } from "next";
import "@/styles/globals.css";
import { Header } from "@/components/layout/Header";

export const metadata: Metadata = {
  title: "CoETL",
  description: "A collaborative platform for ETL processes and data analysis.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body className="antialiased">
        <div className="flex min-h-screen flex-col">
          <Header />
          {children}
        </div>
      </body>
    </html>
  );
}
