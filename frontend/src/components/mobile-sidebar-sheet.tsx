"use client";

import { useEffect, useState } from "react";
import { Dialog } from "@base-ui/react/dialog";
import { Menu, X } from "lucide-react";
import { AppSidebar } from "@/components/app-sidebar";

export function MobileSidebarSheet() {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const desktop = window.matchMedia("(min-width: 1024px)");
    const closeOnDesktop = () => { if (desktop.matches) setOpen(false); };
    desktop.addEventListener("change", closeOnDesktop);
    return () => desktop.removeEventListener("change", closeOnDesktop);
  }, []);

  return <Dialog.Root open={open} onOpenChange={setOpen}>
    <Dialog.Trigger aria-label="打开导航菜单" className="flex size-11 items-center justify-center rounded-md hover:bg-muted lg:hidden"><Menu className="size-5" /></Dialog.Trigger>
    <Dialog.Portal>
      <Dialog.Backdrop className="fixed inset-0 z-50 bg-black/40" />
      <Dialog.Popup className="fixed inset-y-0 left-0 z-50 w-80 max-w-[90vw] outline-none">
        <Dialog.Title className="sr-only">导航菜单</Dialog.Title>
        <Dialog.Close aria-label="关闭导航菜单" className="absolute right-2 top-2.5 z-10 flex size-11 items-center justify-center rounded-md hover:bg-muted"><X className="size-5" /></Dialog.Close>
        <AppSidebar forceVisible onNavigate={() => setOpen(false)} />
      </Dialog.Popup>
    </Dialog.Portal>
  </Dialog.Root>;
}
