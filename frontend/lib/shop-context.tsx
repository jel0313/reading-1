"use client";
/** 出店者画面で「今どのショップを見ているか」を子ページに渡す Context（layout.tsx が値を入れる）。 */
import { createContext, useContext } from "react";
import type { Shop } from "./api";

export const ShopCtx = createContext<Shop | null>(null);
export const useShop = () => useContext(ShopCtx)!;
