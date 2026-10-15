import Link from "next/link";

export function Header() {
  return (
    <header className="navbar bg-base-100 shadow-md">
      <div className="navbar-start ml-4">
        <Link href="/" className="btn btn-ghost text-xl">
          CoETL
        </Link>
      </div>
    </header>
  );
}
