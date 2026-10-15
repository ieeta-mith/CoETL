import Link from "next/link";

export default function HomePage() {
  return (
    <main className="flex flex-1 items-center justify-center px-4">
      <div className="max-w-2xl text-center">
        <h1 className="mb-4 text-5xl font-bold">CoETL</h1>
        <p className="mb-8 text-lg opacity-80">
          A collaborative platform for ETL processes and data analysis.
        </p>
        <Link href="/workflow/editor" className="btn btn-primary">
          Create a workflow
        </Link>
      </div>
    </main>
  );
}
