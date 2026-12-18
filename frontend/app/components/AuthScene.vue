<template>
  <div class="auth-scene">
    <div class="landscape" aria-hidden="true">
      <img src="~/assets/community.webp" alt="" width="1672" height="941" fetchpriority="high">
    </div>
    <div class="caption">
      <FlowBrand />
      <p>Property <span>management</span></p>
    </div>
  </div>
</template>

<style scoped>
.auth-scene {
  position: absolute;
  inset: 0;
  container-type: size;
  overflow: hidden;
  background: linear-gradient(#d1dfe9, #f1e7cd);
  pointer-events: none;
}
/* Keep the photo's focal point in view across different screen proportions. */
.landscape {
  position: absolute;
  top: 0;
  left: 26%;
  transform: translateX(-26%);
  height: max(100%, 56.3cqw);
  aspect-ratio: 1672 / 941;
}
.landscape img { width: 100%; height: 100%; display: block; filter: saturate(.82); }
.landscape::after {
  content: '';
  position: absolute;
  inset: 0;
  background: linear-gradient(160deg, #d7e2efd1, #fff3d740 51%, transparent 76%);
}
.caption { position: relative; padding: clamp(25px, 2.85cqw, 56px) 0 0 4.5cqw; }
.caption p {
  font-size: clamp(40px, 4.4cqw, 86px);
  font-weight: 450;
  line-height: 1.03;
  letter-spacing: -.05em;
  margin-top: clamp(18px, 2.1cqw, 50px);
}
.caption p span { display: block; }
.caption p span::after { content: '.'; color: #f6a611; font-weight: 700; margin-left: .035em; }
@media (max-width: 800px) {
  .auth-scene {
    position: relative;
    height: clamp(clamp(180px, 52vw, 330px), 100svh - 440px, min(96vw, 490px));
  }
  .landscape { left: 10%; transform: translateX(-10%); }
  .caption { padding: 16px 6%; }
  .caption p { display: none; }
  .landscape::after { background: linear-gradient(#dce6f2bb, #f5e5cb22 55%, transparent); }
}
@container (max-width: 800px) and (min-height: 305px) {
  .caption { padding-top: 24px; }
  .caption p { display: block; margin-top: 4px; font-size: 18px; font-weight: 500; letter-spacing: -.03em; }
  .caption p span { display: inline; }
  .caption p span::after { content: none; }
}
</style>
