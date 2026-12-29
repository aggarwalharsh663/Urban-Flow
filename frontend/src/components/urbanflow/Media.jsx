/*
 * Urban Flow - Adaptive Traffic Signal System
 * Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
 *
 * Original Author & Sole Intellectual Property Owner: Urban Flow
 * Any additions, modifications, or contributed files to this project automatically
 * and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
 */

import { useEffect, useState } from "react";
import { authFetch, usesSession } from "../../lib/session";

/**
 * <img> or <video> for a private upload. Such a tag cannot send the session header, so in a browser the file is
 * fetched with it and shown from memory. The session cookie is only sent to /api. The desktop app serves uploads itself and uses the plain address.
 */
export default function Media({ as: Tag = "img", src, ...rest }) {
  const [shown, setShown] = useState("");
  useEffect(() => {
    if (!src || !usesSession()) {
      setShown(src || "");
      return undefined;
    }
    const stop = new AbortController();
    let address = "";
    setShown("");
    authFetch(src.replace("/uploads/", "/api/uploads/"), { signal: stop.signal })
      .then((response) => (response.ok ? response.blob() : Promise.reject(new Error(String(response.status)))))
      .then((file) => {
        if (stop.signal.aborted) return;
        address = URL.createObjectURL(file);
        setShown(address);
      })
      .catch(() => {});
    return () => { stop.abort(); if (address) URL.revokeObjectURL(address); };
  }, [src]);
  return <Tag {...rest} src={shown || undefined} />;
}
