export interface FileDiff {
  oldPath: string;
  newPath: string;
  oldText: string;
  newText: string;
  hunks: number;
  isNew: boolean;
  isDeleted: boolean;
}

interface FileBuilder {
  oldPath: string;
  newPath: string;
  oldLines: string[];
  newLines: string[];
  hunks: number;
  inHunk: boolean;
  invalid: boolean;
}

function cleanPath(raw: string): string {
  const withoutTimestamp = raw.split("\t")[0].trim();
  if (!withoutTimestamp || withoutTimestamp === "/dev/null") {
    return "";
  }
  if (withoutTimestamp.startsWith("a/") || withoutTimestamp.startsWith("b/")) {
    return withoutTimestamp.slice(2);
  }
  return withoutTimestamp;
}

const HUNK_RE = /^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@/;

function parseGitPaths(line: string): [string, string] | null {
  const match = /^diff --git a\/(.+) b\/(.+)$/.exec(line);
  if (!match) {
    return null;
  }
  return [match[1], match[2]];
}

function finalize(builder: FileBuilder | null, files: FileDiff[]): boolean {
  if (!builder) {
    return true;
  }
  if (builder.invalid) {
    return false;
  }
  if (builder.hunks === 0) {
    return true;
  }
  files.push({
    oldPath: builder.oldPath,
    newPath: builder.newPath,
    oldText: builder.oldLines.join("\n"),
    newText: builder.newLines.join("\n"),
    hunks: builder.hunks,
    isNew: builder.oldPath === "",
    isDeleted: builder.newPath === "",
  });
  return true;
}

export function parseUnifiedDiff(patch: string): FileDiff[] | null {
  if (typeof patch !== "string" || !patch.trim()) {
    return null;
  }
  const normalized = patch.replace(/\r\n/g, "\n").replace(/\r/g, "\n");
  const lines = normalized.split("\n");
  if (lines.length > 0 && lines[lines.length - 1] === "") {
    lines.pop();
  }

  const files: FileDiff[] = [];
  let current: FileBuilder | null = null;
  let oldRemaining = 0;
  let newRemaining = 0;

  const startFile = (oldPath = "", newPath = ""): FileBuilder => ({
    oldPath,
    newPath,
    oldLines: [],
    newLines: [],
    hunks: 0,
    inHunk: false,
    invalid: false,
  });

  for (const line of lines) {
    if (line.startsWith("diff --git ")) {
      if (!finalize(current, files)) {
        return null;
      }
      const paths = parseGitPaths(line);
      current = startFile(paths?.[0] ?? "", paths?.[1] ?? "");
      oldRemaining = 0;
      newRemaining = 0;
      continue;
    }

    if (line.startsWith("--- ")) {
      if (current && !current.inHunk && current.hunks === 0) {
        current.oldPath = cleanPath(line.slice(4));
      } else {
        if (!finalize(current, files)) {
          return null;
        }
        current = startFile(cleanPath(line.slice(4)));
      }
      oldRemaining = 0;
      newRemaining = 0;
      continue;
    }

    if (line.startsWith("+++ ")) {
      if (!current) {
        current = startFile("", cleanPath(line.slice(4)));
      } else {
        current.newPath = cleanPath(line.slice(4));
      }
      continue;
    }

    const hunkMatch = HUNK_RE.exec(line);
    if (hunkMatch) {
      if (!current) {
        current = startFile();
      }
      current.hunks += 1;
      current.inHunk = true;
      oldRemaining = hunkMatch[2] === undefined ? 1 : Number(hunkMatch[2]);
      newRemaining = hunkMatch[4] === undefined ? 1 : Number(hunkMatch[4]);
      continue;
    }

    if (!current || !current.inHunk) {
      continue;
    }

    if (oldRemaining <= 0 && newRemaining <= 0) {
      continue;
    }

    if (line.startsWith("\\")) {
      continue;
    }

    if (line.startsWith(" ")) {
      const content = line.slice(1);
      current.oldLines.push(content);
      current.newLines.push(content);
      oldRemaining -= 1;
      newRemaining -= 1;
      continue;
    }

    if (line.startsWith("-")) {
      current.oldLines.push(line.slice(1));
      oldRemaining -= 1;
      if (oldRemaining < 0) {
        current.invalid = true;
      }
      continue;
    }

    if (line.startsWith("+")) {
      current.newLines.push(line.slice(1));
      newRemaining -= 1;
      if (newRemaining < 0) {
        current.invalid = true;
      }
      continue;
    }

    if (line === "") {
      current.oldLines.push("");
      current.newLines.push("");
      oldRemaining -= 1;
      newRemaining -= 1;
      continue;
    }

    current.invalid = true;
  }

  if (!finalize(current, files)) {
    return null;
  }
  return files.length > 0 ? files : null;
}
