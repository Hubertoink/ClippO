import { open, type OpenDialogOptions } from "@tauri-apps/plugin-dialog";

let openDialogs = 0;
export const fileDialogOpen = () => openDialogs > 0;

export async function chooseFiles<T extends OpenDialogOptions>(options: T) {
  openDialogs++;
  try { return await open(options); }
  finally { openDialogs--; }
}
