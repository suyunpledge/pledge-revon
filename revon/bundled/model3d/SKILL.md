---
name: model3d
version: 3.3.0
description: 3D 建模与 Blender 真 3D 雕塑 / VisFunc 精细建模 — model3d_blender (bpy + PBR + 多视图工作室渲染), model3d_visfunc, model3d_trace_layers, model3d_build
allowed-tools: [model3d_blender, model3d_visfunc, model3d_trace_layers, model3d_build, model3d_inspect, view_image, read_file, list_dir]
---
# Revon 精细建模

工作顺序为 plan → build → check → export。先明确用途、视角、真实尺寸、必须保留的细节与输出格式，然后选择下列路线。保持当前权限，附件只用当前会话提供的引用。

## 参考图与尺度

- 有图先看原图。用 model3d_trace_layers 的 guide 模式读取原图尺寸、前景范围、带坐标的引导图和 detail_boxes_px。左上角是坐标原点，向右、向下为正。绿色线是前景估计。用 focus_xyxy 放大眼睛、花纹、轮廓尖角、接触处、标牌或褶皱，仍使用原图像素。边缘密度只提示值得检查的区域。
- 核对前景是否漏掉底座、细杆或混入背景。可在 guide 传 mask_edits 指定顺序修正，每项写 op 和 outline，例如 {"op":"exclude","outline":[[12,15],[32,15],[22,26]]}。include 补选，exclude 排除。在 sculpt 和成品 reference 核验中复用同一组修正。避免直接用校验结果反推掩膜来提高分数。框边截断处、不可见表面和无依据的结构要说明限制。
- 机械件缺少标定尺寸时询问用户。展示用单图若用户没有要求比例，可注明展示高度假设。图中透视缩短和被遮挡的结构不能当作实测值。

## 零件与正投影

- 平板用 model3d_visfunc，给 path、mode="extrude"、width_mm 和 thickness_mm。回转件用 mode="revolve" 和最大直径 width_mm。后者要求轴对称实心侧影。已知孔径、孔距、螺栓圈、长槽方向、轴肩位置、最小边距逐项与返回值比对。采样拟合误差与制造公差分别说明。
- 完整保留返回的 spec 和 expect，传给 model3d_build。工作台中的 visfunc 引用只属于当前轮次，失效就从原图重新测量。独立尺寸请求可直接用 {"units":"mm","model":{"op":"box","size":[60,40,5]}}，使用 difference、union、extrude、revolve、sweep 或 assembly 构造复杂形状。布尔刀具应贯穿目标，避免面恰好相切。
- 需要打印时用 purpose="print"。expect 可传 size（不限制的轴为 null）、through_holes、shells、watertight、volume、tolerance。检查床面、悬垂、单位、连通性和法向。几何检查无法代替材料、强度和实际切片验证。

## 角色、雕塑与曲面

- 单张图做展示浮雕时，明确 mode="sculpt"、height_mm，分区给 name、outline 和有依据的厚度及偏移。正 offset_mm 更靠近正面。用 dome 表示圆润体块，bevel 表示薄片，slab 表示平面。先大形再细节，避免给每个图形随意增加厚度。grid_res 80–320，默认 256，实际采样受总面数限制。detail_mm 为明暗推断的浅浮雕上限，平面文字或印花可设为 0。texture=false 可检查纯几何。
- 检查 sampled_regions 的覆盖、参数调整和 skipped_regions。若需要多件分离的浮雕，用 mode="trace"，逐层提供 thickness_mm、depth_mm、offset_mm 和轮廓。比较分层描图与原图前景时查看 outline_check 的 comparison_target。对着自画轮廓的符合度不能替代原图对照。
- 需要真正多面立体结构且 Blender 可用时使用 model3d_blender。按米计算，Z 向上，正面朝 -Y。只在授权工作区输出。调用 kit.clear_scene()，再建模，最后调用 kit.export_model(OUT_GLB, stl_path=OUT_STL or None, blend_path=OUT_BLEND or None, preview_path=OUT_PREVIEW)。保留未经修改的附件引用字符串，工作台会验证快照。
- 角色设定图先用 model3d_trace_layers，mode="turnaround"，给原图 path 和 height_mm。默认识别水平排列的正、左、背、右四个主体。看标框引导图后核对方向，若顺序不同或检测不确定，手动传 view_boxes_px，以 front、left、back、right 标为四个原图像素框。left_faces 表示左侧图角色朝向。纸面说明、色卡和孤立道具不应当作人物视图。
- 对比正背与左右的镜像差异。姿态冲突时说明采用哪一面、哪些结构需要补视角。仅出现在正面的举起道具可保留，必要时用 preserve_front_props=false 排除。把返回的 turnaround 对象、原图 reference_image、输出 path 传给 model3d_blender，无需填写 script。它生成的是依据剪影和贴图恢复的近似形体。独立精细道具、可换表情和需要结构分件的模型仍要按部件建模。
- 四视图成品用 model3d_inspect 加 reference={path:同一图片引用,turnaround:原测量对象} 独立核对同一比例的四个视角，逐面检查最差区域。用户指定 min_iou 或 max_p95_px 时在 reference 中填写，各视角都必须达标。图像与已测量快照不符时重新分析。
- 单图可用 kit.make_image_mapper(image_path, subject_bbox_px, target_height_m=0.15)，再用 kit.make_unified_front_figurine 或 kit.make_sculpted_part_from_polygon。只为原图存在的部位建独立体块、发束、连接件或镂空。单图侧背厚度属于推断。

## 成品复核

- 多部件装配用 model3d_inspect 的 expect={"contact_tolerance_mm":0} 只测量表面接触。要求无悬空时再加 contact_groups=1。关注部件名、间隙和两侧定位坐标。完全内嵌的独立壳体也会单列，先区分配件、内腔和漏接，再修改。一组相互接触的壳体不一定能直接打印。需要打印单壳时另核验 shells=1 与 watertight=true。

- 展示模型优先 GLB，purpose="visual"，可附加 formats=["stl"]。检查画面、背面、侧向轮廓、单位、三角面、开边、非流形边、反向面、缺少的导出及 checks_passed。检查同一次导出的 preview 和文件路径。有问题先定位误差再局部调整。
- 用 model3d_inspect 读取真实成品，按需传 reference，例如 {"path":"原图引用","view":"front","foreground":"subject","detail_boxes_px":[[100,100,230,190]]}。平板用 top 视角及 foreground="auto"。已知标定时传 mm_per_pixel，已知投影原点时附 origin_px。未标定时只按高度等比例对齐，不能证明物理尺寸。min_iou 和 max_p95_px 用于明确的验收要求。
- 阅读 largest_gap.source_xy 和边界偏差，再回到原图局部确认。内部细节框没有外轮廓时检查可见深度范围和纹理预览。区分轮廓重合、纹理对齐与真实三维还原，陈述未验证项。若文件或参考图变化，用当前版本重新核验。
