import React from "react";

export type TagVariant =
  | "todo"
  | "doing"
  | "verified"
  | "failed"
  | "skipped"
  | "project"
  | "course"
  | "none"
  | "exposure"
  | "working"
  | "strong"
  | "neutral";

interface TagProps {
  label: string;
  variant?: TagVariant;
  className?: string;
}

export function Tag({ label, variant = "neutral", className = "" }: TagProps) {
  let colorStyles = "";

  switch (variant) {
    case "doing":
      // blue (#E1F3FE / #1F6C9F)
      colorStyles =
        "bg-[#E1F3FE] text-[#1F6C9F] border-[#CDE9FC] dark:bg-[rgba(31,108,159,0.22)] dark:text-[#74C0FC] dark:border-[rgba(31,108,159,0.35)]";
      break;
    case "verified":
    case "strong":
      // green (#EDF3EC / #346538)
      colorStyles =
        "bg-[#EDF3EC] text-[#346538] border-[#DAE8D8] dark:bg-[rgba(52,101,56,0.22)] dark:text-[#8CE99A] dark:border-[rgba(52,101,56,0.35)]";
      break;
    case "todo":
    case "working":
      // yellow (#FBF3DB / #956400)
      colorStyles =
        "bg-[#FBF3DB] text-[#956400] border-[#F4E7BD] dark:bg-[rgba(149,100,0,0.22)] dark:text-[#F59F00] dark:border-[rgba(149,100,0,0.35)]";
      break;
    case "failed":
      // red (#FDEBEC / #9F2F2D)
      colorStyles =
        "bg-[#FDEBEC] text-[#9F2F2D] border-[#FACFD2] dark:bg-[rgba(159,47,45,0.22)] dark:text-[#FFA8A8] dark:border-[rgba(159,47,45,0.35)]";
      break;
    case "exposure":
    case "project":
    case "course":
    case "skipped":
    case "none":
    case "neutral":
    default:
      colorStyles =
        "bg-[#F1F1EF] text-[#787774] border-[#E5E5E3] dark:bg-[#252525] dark:text-[#9B9A97] dark:border-[#333333]";
      break;
  }

  return (
    <span
      className={`inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-mono tracking-wider uppercase border ${colorStyles} ${className}`}
    >
      {label}
    </span>
  );
}
