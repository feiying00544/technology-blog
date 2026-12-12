# 局部人物编辑提示词

按当前输入顺序替换占位内容，删除未请求的模块。明确每张图片的角色；不要把所有参考属性自动纳入编辑。

## 共用骨架

```text
Use case: identity-preserve.
Task: a local appearance edit of one existing portrait.
Input image 1: EDIT TARGET, [file/version and a visual description].
Input image 2: [SKIN / HAIRSTYLE / OTHER] REFERENCE ONLY, [visual description].
[Input image 3: another explicitly scoped reference, if needed.]

Change only: [the user's requested attributes].
Reference mapping: [which reference controls each attribute].

STRICT INVARIANTS: preserve the target's identity, facial geometry and proportions,
nose, eyes, eyebrows, mouth, expression, gaze, ears, jaw contour, head angle, pose,
framing, clothing, background, medium and original aspect ratio, except where a
requested edit necessarily affects that region. Preserve all unaffected regions as
faithfully as possible. Do not copy the reference's facial structure, pose, outfit,
or backdrop. No unrequested age changes, makeup, reshaping or new facial marks.

[Add only the relevant edit modules below.]
Output: ONE edited target image. No comparison collage, labels, text or watermark.
```

## 仅匹配肤色和质感

```text
Match the target's facial skin to the reference face in hue, saturation, brightness
and degree of smoothness as closely as possible. Correct [observed color cast]
and [observed texture difference] toward [visible reference characteristics].
Keep fine natural pores and facial volume at the reference's level of detail.
Retain plausible shadows for the target angle; do not flatten the face or apply a
global color filter. Blend the correction naturally across forehead, cheeks, nose
and chin, and into adjacent ear/neck skin only where needed to avoid a hard seam.
Preserve hairstyle, hair color, hair strands, eyebrows and all other unaffected
regions. Avoid waxy skin and excessive blur.
```

不要在模板里预设所有人都应该“更白、更年轻、更光滑”。先观察参考图，肤色可以更深，质感也可以更粗糙；目标是匹配用户选定的参考。

## 在已修图上继续匹配发型

```text
The target is the previously edited version. Its existing skin tone and skin
smoothness MUST REMAIN UNCHANGED in this hairstyle-only edit.
Replace only the scalp hairstyle to match the reference's [observed crown volume,
part location, fringe shape and length, hair flow, temple coverage and sideburns].
Match part location and sweep direction in the person's own head coordinates,
reconstructed naturally at the target's [three-quarter / side / other] angle.
Do not turn the head toward the camera. Change the hair silhouette only as needed
for the requested style, with realistic strands, scene lighting and clean hairline
transitions. Preserve the target's hair color unless color matching was requested.
[If explicitly requested: also match the reference hair color.]
Keep facial skin, face shape, expression and all other unaffected regions unchanged.
```

## 同时匹配多个属性或多个参考

在共用骨架中分别写清，例如 `Image 2 controls skin tone and texture; Image 3 controls hairstyle only`，再组合对应模块，去掉相互矛盾的不变项。不要同时写“保留原发型”和“替换发型”。

多个目标各有一条调用及目标描述。共享参考不意味着共享姿态、光照或背景；侧面需要按头部视角合理重建。未显示的侧后脑细节属于近似推断，不能承诺与真人完全相同。

## 发现漂移后的单项修正

```text
Use the provided latest edited image as the base.
Correct only [one observed defect] to [specific desired appearance], following
[the relevant reference]. Preserve all other already-corrected attributes and the
original target's identity, facial geometry, expression, head angle and composition.
Do not introduce any additional retouching.
```

示例使用方式：

- “图 A、B 的肤色和质感参考图 C，另存到指定目录。”只用肤色模块。
- “在上一版基础上，发型也改成图 C。”沿用上一版，使用发型模块并锁定肤色。
- “只借鉴这张的发型，保留我的脸和发色。”以用户照片为目标，参考只控制发型。
