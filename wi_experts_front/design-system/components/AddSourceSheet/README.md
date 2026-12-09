# AddSourceSheet

The "Add a source" sheet of the Twin tab: a public link or a PDF/Word file, marked as the expert's own words or a
reference. The source only enters the twin after the expert reviews "What Wi learned".

- Opened from the Twin tab or from What it knows. It is a `Sheet` with the role `ChoiceChips` ("I made this" /
  "Someone I follow"), a link `TextField` (or an upload button for PDF/Word), and the primary "Add source".
- After adding, the source page opens in `reading`; when it is ready the expert keeps or crosses out 5–15 points and
  confirms. Nothing is used by the twin before that.
- Errors: unsafe URL, unsupported type, file too large. The daily source cap (10 new or reprocessed sources per
  expert per day, D27) says: **"You've added a lot today. Try again tomorrow."** The training cap has its own
  message and is separate.
- Uses `Sheet`, `ChoiceChips`, `TextField`, `Button`, `Callout` and `UploadIcon`. The React implementation is
  `src/components/app/twin/AddSourceSheet.tsx` because it calls the API; the visual rules live here.
