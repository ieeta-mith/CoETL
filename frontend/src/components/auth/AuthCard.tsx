import React from "react";

export function AuthCard({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <main className="flex flex-1 items-center justify-center bg-base-200 px-4 py-8">
      <div className="card w-full max-w-md bg-base-100 shadow-xl">
        <div className="card-body">
          <h1 className="card-title mb-4 justify-center text-2xl font-bold">{title}</h1>
          {children}
        </div>
      </div>
    </main>
  );
}

export function Notice({ kind, children }: { kind: "error" | "success"; children: React.ReactNode }) {
  return (
    <div
      role={kind === "error" ? "alert" : "status"}
      className={`alert mb-4 ${kind === "error" ? "alert-error" : "alert-success"}`}
    >
      <span>{children}</span>
    </div>
  );
}

export function PasswordRules() {
  return (
    <p className="text-sm text-base-content/70">
      At least 12 characters, with an uppercase letter, a lowercase letter, a number and a special
      character.
    </p>
  );
}
