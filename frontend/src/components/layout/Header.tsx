"use client";

import Link from "next/link";
import { ChevronDown, LogOut, User } from "lucide-react";
import { useAuth } from "@/contexts/AuthContext";

export function Header() {
  const { user, isAuthenticated, loading, logout } = useAuth();

  return (
    <header className="navbar bg-base-100 shadow-md">
      <div className="navbar-start ml-4">
        <Link href="/" className="btn btn-ghost text-xl">
          CoETL
        </Link>
      </div>

      <div className="navbar-center">
        {isAuthenticated && (
          <>
            <Link href="/dashboard" className="btn btn-ghost">
              Dashboard
            </Link>
            <Link href="/organizations" className="btn btn-ghost">
              Organizations
            </Link>
          </>
        )}
      </div>

      <div className="navbar-end mr-4">
        {loading ? null : !isAuthenticated ? (
          <div className="flex gap-2">
            <Link href="/auth/login" className="btn btn-ghost">
              Sign In
            </Link>
            <Link href="/auth/signup" className="btn btn-primary">
              Sign Up
            </Link>
          </div>
        ) : (
          <div className="dropdown dropdown-end">
            <div tabIndex={0} role="button" className="btn btn-ghost gap-2 px-2">
              <div className="avatar avatar-placeholder">
                <div className="w-8 rounded-full bg-neutral text-neutral-content">
                  <span className="text-sm">
                    {(user?.full_name || user?.email || "?").charAt(0).toUpperCase()}
                  </span>
                </div>
              </div>
              <span className="hidden font-medium md:inline">
                {user?.full_name || user?.email?.split("@")[0]}
              </span>
              <ChevronDown className="h-4 w-4 opacity-50" />
            </div>
            <ul
              tabIndex={0}
              className="menu menu-sm dropdown-content z-[1] mt-3 w-52 rounded-box bg-base-100 p-2 shadow"
            >
              <li>
                <Link href="/profile" className="flex w-full items-center gap-2 text-left">
                  <User className="h-4 w-4" />
                  Profile
                </Link>
              </li>
              <li>
                <button type="button" onClick={logout} className="flex w-full items-center gap-2 text-left">
                  <LogOut className="h-4 w-4" />
                  Sign Out
                </button>
              </li>
            </ul>
          </div>
        )}
      </div>
    </header>
  );
}
