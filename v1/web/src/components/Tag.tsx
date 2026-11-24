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
  | "neutral"
  // Jobs
  | "apply"
  | "stretch"
  | "skip"
  | "saved"
  | "preparing"
  | "applied"
  | "interview"
  | "offer"
  | "rejected"
  | "withdrawn"
  // Learning
  | "suggested"
  | "planned"
  | "in_progress"
  | "done"
  | "dismissed"
  | "certification"
  | "exam"
  | "book"
  | "practice"
  // Posts
  | "draft"
  | "posted"
  | "discarded";

interface TagProps {
  label: string;
  variant?: TagVariant | string;
  className?: string;
}

export function Tag({ label, variant = "neutral", className = "" }: TagProps) {
  let colorStyles = "";

  switch (variant) {
    case "doing":
    case "interview":
    case "in_progress":
    case "preparing":
      // blue (#E1F3FE / #1F6C9F)
      colorStyles =
        "bg-[#E1F3FE] text-[#1F6C9F] border-[#CDE9FC] dark:bg-[rgba(31,108,159,0.22)] dark:text-[#74C0FC] dark:border-[rgba(31,108,159,0.35)]";
      break;

    case "verified":
    case "strong":
    case "apply":
    case "offer":
    case "done":
    case "posted":
      // green (#EDF3EC / #346538)
      colorStyles =
        "bg-[#EDF3EC] text-[#346538] border-[#DAE8D8] dark:bg-[rgba(52,101,56,0.22)] dark:text-[#8CE99A] dark:border-[rgba(52,101,56,0.35)]";
      break;

    case "todo":
    case "working":
    case "stretch":
    case "applied":
    case "planned":
    case "suggested":
    case "draft":
      // yellow (#FBF3DB / #956400)
      colorStyles =
        "bg-[#FBF3DB] text-[#956400] border-[#F4E7BD] dark:bg-[rgba(149,100,0,0.22)] dark:text-[#F59F00] dark:border-[rgba(149,100,0,0.35)]";
      break;

    case "failed":
    case "rejected":
      // red (#FDEBEC / #9F2F2D)
      colorStyles =
        "bg-[#FDEBEC] text-[#9F2F2D] border-[#FACFD2] dark:bg-[rgba(159,47,45,0.22)] dark:text-[#FFA8A8] dark:border-[rgba(159,47,45,0.35)]";
      break;

    case "saved":
    case "withdrawn":
    case "dismissed":
    case "discarded":
    case "skip":
    case "skipped":
    case "project":
    case "course":
    case "certification":
    case "exam":
    case "book":
    case "practice":
    case "exposure":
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
