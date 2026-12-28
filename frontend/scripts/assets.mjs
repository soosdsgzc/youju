import { cp, writeFile } from "node:fs/promises";
for (const path of ["public", ".next/static"]) {
  await cp(path, ".next/standalone/" + path, { recursive: true });
}
await writeFile(".next/standalone/.accounts-ready", "1\n");
