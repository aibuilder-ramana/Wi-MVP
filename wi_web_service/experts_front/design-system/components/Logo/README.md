# Logo

The Wi mark — a blue "W" with a green dot on the "i" — as the React component every screen uses. The asset and the
mark's rules live in `../../assets/Logos/README.md`; this is the wrapper, not a second copy of the mark.

- Sizes: **28px** in screen headers, **40px** in chat headers, **56–66px** in hero moments. `size` prop, default 28.
- The component reads the single copy of `wi-logo.png` from `design-system/assets/Logos/` through `next/image`
  (`priority`). Never import the PNG directly from a screen.
- `alt="Wi"` by default; pass `alt=""` when the name is written next to it (the header does this).
- Never recolor, stretch or put it on a busy photo. The mark's colors are `brand-blue-logo` and `brand-green`,
  decorative only: for UI actions use `brand-blue`.
- Not a brand lockup by itself: the name is text next to the mark, not part of the image.
