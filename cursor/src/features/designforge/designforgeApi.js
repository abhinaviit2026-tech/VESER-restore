export function decodeFile(message, mime='application/octet-stream') {
  const bytes=Uint8Array.from(atob(message.data),c=>c.charCodeAt(0));
  return URL.createObjectURL(new Blob([bytes],{type:mime}));
}
