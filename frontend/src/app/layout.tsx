import type { Metadata } from "next";
import { headers } from "next/headers";
import "@/styles/globals.css";
import { Header } from "@/components/layout/Header";
import { AuthProvider } from "@/contexts/AuthContext";
import { ToastProvider } from "@/contexts/ToastContext";

export const metadata: Metadata = {
  title: "CoETL",
  description: "A collaborative platform for ETL processes and data analysis.",
};

export default async function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  // Reading the request's own headers - not just the nonce's value, the act of reading them at
  // all - is what stops Next.js from statically optimising this page. A statically generated page
  // has no per-request nonce to give its own scripts, so middleware.ts's fresh one would never
  // reach them and every script on the page would be refused by the policy that same nonce sets.
  await headers();

  return (
    <html lang="en">
      <body className="antialiased">
        <AuthProvider>
          <ToastProvider>
            <div className="flex min-h-screen flex-col">
              <Header />
              {children}
            </div>
          </ToastProvider>
        </AuthProvider>
      </body>
    </html>
  );
}
