const FOLDER_PATTERNS = [
  /\/folders\/([a-zA-Z0-9_-]{10,})/,
  /[?&]id=([a-zA-Z0-9_-]{10,})/,
];
const RAW_ID_PATTERN = /^[a-zA-Z0-9_-]{10,}$/;

export function validateDriveFolderInput(input) {
  const raw = (input || "").trim();
  if (!raw) {
    return { valid: false, folderId: null, error: "Enter a Google Drive folder URL." };
  }

  if (raw.includes("/file/d/")) {
    return {
      valid: false,
      folderId: null,
      error: "That is a single file link. Paste a Google Drive folder link instead.",
    };
  }

  for (const pattern of FOLDER_PATTERNS) {
    const match = raw.match(pattern);
    if (match) {
      return { valid: true, folderId: match[1], error: null };
    }
  }

  if (RAW_ID_PATTERN.test(raw)) {
    return { valid: true, folderId: raw, error: null };
  }

  return {
    valid: false,
    folderId: null,
    error: "Invalid Google Drive folder URL (expected .../drive/folders/<ID>).",
  };
}
