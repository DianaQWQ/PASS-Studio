# Regression tests for joint de_bar / de_venn with group-specific and acetyl uncorrected sheets.
if (.Platform$OS.type == "windows") {
  invisible(try(Sys.setlocale("LC_CTYPE", ""), silent = TRUE))
}
project_lib <- file.path(getwd(), ".Rlib")
if (dir.exists(project_lib)) .libPaths(c(project_lib, .libPaths()))
source(file.path("R", "config.R"), encoding = "UTF-8")
source(file.path("R", "graph_joint.R"), encoding = "UTF-8")

make_fixture <- function(root, include_supplemental = TRUE, empty_supplemental = FALSE) {
  pro_dir <- file.path(root, "protein")
  ace_dir <- file.path(root, "acetyl")
  dir.create(pro_dir, recursive = TRUE)
  dir.create(ace_dir, recursive = TRUE)

  pro_all <- data.frame(
    `Protein accession` = c("XP_1.1", "XP_2.1", "XP_3.1", "XP_4.1"),
    `Gene name` = c("G_up_both", "G_down_dup", "G_not_de_then_spec", "G_pro_only_down"),
    `LFQ intensity SCRaV_1` = c(100, 10, 50, 10),
    `LFQ intensity SCRaV_2` = c(110, 12, 55, 11),
    `LFQ intensity SCRaV_3` = c(120, 11, 52, 12),
    `LFQ intensity Con_1` = c(20, 90, 50, 80),
    `LFQ intensity Con_2` = c(22, 95, 54, 85),
    `LFQ intensity Con_3` = c(21, 92, 51, 82),
    `FC (SCRaV/Con)` = c(3.0, 0.3, 1.05, 0.4),
    `P-value` = c(0.005, 0.004, 0.70, 0.01),
    check.names = FALSE, stringsAsFactors = FALSE)

  pro_sheets <- list(All = pro_all)
  if (include_supplemental) {
    if (empty_supplemental) {
      empty_spec <- pro_all[0, c("Protein accession", "Gene name", "LFQ intensity SCRaV_1", "LFQ intensity Con_1")]
      pro_sheets[["实验组特异检出"]] <- empty_spec
      pro_sheets[["对照组特异检出"]] <- empty_spec
    } else {
      # G_not_de_then_spec was Not DE in All -> becomes Up (Group-specific).
      # G_spec_conflict appears in BOTH specific sheets -> higher LFQ sum (case=300 vs ctrl=120) wins Up.
      pro_sheets[["实验组特异检出"]] <- data.frame(
        `Protein accession` = c("XP_10.1", "XP_11.1", "XP_12.1"),
        `Gene name` = c("G_not_de_then_spec", "G_spec_shared_up", "G_spec_conflict"),
        `LFQ intensity SCRaV_1` = c(50, 80, 100),
        `LFQ intensity SCRaV_2` = c(60, 90, 100),
        `LFQ intensity SCRaV_3` = c(70, 85, 100),
        `LFQ intensity Con_1` = c(0, 0, 0),
        `LFQ intensity Con_2` = c(0, 0, 0),
        `LFQ intensity Con_3` = c(0, 0, 0),
        check.names = FALSE, stringsAsFactors = FALSE)
      # G_down_dup is ALREADY Conventional Down in All -> must NOT double-count into Group-specific.
      pro_sheets[["对照组特异检出"]] <- data.frame(
        `Protein accession` = c("XP_20.1", "XP_21.1", "XP_22.1"),
        `Gene name` = c("G_down_dup", "G_spec_ctrl_only", "G_spec_conflict"),
        `LFQ intensity SCRaV_1` = c(0, 0, 0),
        `LFQ intensity SCRaV_2` = c(0, 0, 0),
        `LFQ intensity SCRaV_3` = c(0, 0, 0),
        `LFQ intensity Con_1` = c(40, 60, 40),
        `LFQ intensity Con_2` = c(45, 65, 40),
        `LFQ intensity Con_3` = c(42, 62, 40),
        check.names = FALSE, stringsAsFactors = FALSE)
    }
  }
  writexl::write_xlsx(pro_sheets, file.path(pro_dir, "pro_DE.xlsx"))

  ace_merged <- data.frame(
    `ACE protein accession` = c("XP_1.1", "XP_2.1", "XP_11.1", "XP_30.1", "XP_31.1", "XP_32.1", "XP_33.1"),
    `Gene name` = c("G_up_both", "G_down_dup", "G_spec_shared_up", "G_ace_ctrl", "G_ace_unc_up", "G_ace_unc_down", "G_ace_unc_ns"),
    `FC (Corrected)` = c(2.5, 0.5, NA_real_, NA_real_, NA_real_, NA_real_, NA_real_),
    `P-value (Corrected)` = c(0.01, 0.02, NA_real_, NA_real_, NA_real_, NA_real_, NA_real_),
    check.names = FALSE, stringsAsFactors = FALSE)
  ace_sheets <- list(Merged_Data = ace_merged)
  if (include_supplemental) {
    if (empty_supplemental) {
      ace_sheets[["实验组特异检出"]] <- ace_merged[0, c("ACE protein accession", "Gene name")]
      ace_sheets[["对照组特异检出"]] <- ace_merged[0, c("ACE protein accession", "Gene name")]
      ace_sheets[["未校正补充比较"]] <- data.frame(
        `ACE protein accession` = character(0), `Gene name` = character(0),
        `未校正 FC` = numeric(0), `原始 P 值` = numeric(0),
        check.names = FALSE, stringsAsFactors = FALSE)
    } else {
      ace_sheets[["实验组特异检出"]] <- data.frame(
        `ACE protein accession` = "XP_11.1", `Gene name` = "G_spec_shared_up",
        check.names = FALSE, stringsAsFactors = FALSE)
      ace_sheets[["对照组特异检出"]] <- data.frame(
        `ACE protein accession` = "XP_30.1", `Gene name` = "G_ace_ctrl",
        check.names = FALSE, stringsAsFactors = FALSE)
      ace_sheets[["未校正补充比较"]] <- data.frame(
        `ACE protein accession` = c("XP_31.1", "XP_32.1", "XP_33.1"),
        `Gene name` = c("G_ace_unc_up", "G_ace_unc_down", "G_ace_unc_ns"),
        `未校正 FC` = c(2.0, 0.4, 1.1),
        `原始 P 值` = c(0.01, 0.02, 0.50),
        check.names = FALSE, stringsAsFactors = FALSE)
    }
  }
  writexl::write_xlsx(ace_sheets, file.path(ace_dir, "ace_pro_merged.xlsx"))
  list(pro_dir = pro_dir, ace_dir = ace_dir)
}

metric_of <- function(res, key) as.integer(res$summary$value[res$summary$metric == key])

# 1. Full supplemental fixture at default thresholds (1.5 / 0.667 / 0.05)
root_full <- tempfile("joint-supp-full-")
fix <- make_fixture(root_full, include_supplemental = TRUE, empty_supplemental = FALSE)
bar <- graph_joint_build("de_bar", fix$pro_dir, fix$ace_dir, character())
venn <- graph_joint_build("de_venn", fix$pro_dir, fix$ace_dir, character())

# Protein Up: G_up_both (Conventional=1) + G_not_de_then_spec, G_spec_shared_up, G_spec_conflict (Group-specific=3) = 4
# Protein Down: G_down_dup, G_pro_only_down (Conventional=2) + G_spec_ctrl_only (Group-specific=1; G_down_dup not double-counted!) = 3
# Acetyl Up: G_up_both (Corrected=1) + G_spec_shared_up (Group-specific=1) + G_ace_unc_up (Uncorrected=1) = 3
# Acetyl Down: G_down_dup (Corrected=1) + G_ace_ctrl (Group-specific=1) + G_ace_unc_down (Uncorrected=1) = 3
stopifnot(
  metric_of(bar, "protein_up") == 4L,
  metric_of(bar, "protein_up_conventional") == 1L,
  metric_of(bar, "protein_up_group_specific") == 3L,
  metric_of(bar, "protein_down") == 3L,
  metric_of(bar, "protein_down_conventional") == 2L,
  metric_of(bar, "protein_down_group_specific") == 1L,
  metric_of(bar, "acetyl_up") == 3L,
  metric_of(bar, "acetyl_up_corrected") == 1L,
  metric_of(bar, "acetyl_up_group_specific") == 1L,
  metric_of(bar, "acetyl_up_uncorrected") == 1L,
  metric_of(bar, "acetyl_down") == 3L,
  metric_of(bar, "acetyl_down_corrected") == 1L,
  metric_of(bar, "acetyl_down_group_specific") == 1L,
  metric_of(bar, "acetyl_down_uncorrected") == 1L,
  "Acetylomics" %in% bar$data$omics,
  !("Acetylomics (corrected)" %in% bar$data$omics),
  identical(names(bar$data), c("omics", "regulation", "source", "source_label", "count", "total", "color"))
)

# Exact 1:1 consistency between de_bar and de_venn
stopifnot(
  metric_of(venn, "protein_up") == metric_of(bar, "protein_up"),
  metric_of(venn, "protein_down") == metric_of(bar, "protein_down"),
  metric_of(venn, "acetyl_up") == metric_of(bar, "acetyl_up"),
  metric_of(venn, "acetyl_down") == metric_of(bar, "acetyl_down"),
  # Up overlap: G_up_both (conv) + G_spec_shared_up (spec) = 2; conventional-only = 1
  metric_of(venn, "shared_up") == 2L,
  metric_of(venn, "shared_up_conventional_only") == 1L,
  # Down overlap: G_down_dup (conv) = 1
  metric_of(venn, "shared_down") == 1L,
  metric_of(venn, "shared_down_conventional_only") == 1L,
  metric_of(venn, "shared_all_de") == 3L,
  metric_of(venn, "shared_all_de_conventional_only") == 2L,
  all(c("protein_source", "acetyl_source") %in% names(venn$data)),
  venn$data$protein_source[venn$data$gene == "G_down_dup"] == "Conventional",
  venn$data$protein_source[venn$data$gene == "G_spec_shared_up"] == "Group-specific",
  venn$data$acetyl_source[venn$data$gene == "G_spec_shared_up"] == "Group-specific",
  venn$data$acetyl_source[venn$data$gene == "G_ace_unc_up"] == "Uncorrected",
  venn$data$protein_status[venn$data$gene == "G_spec_conflict"] == "Up"
)

# 2. Dynamic up_fc threshold (up_fc = 2.5 drops G_ace_unc_up which has uncorrected FC = 2.0)
bar_strict <- graph_joint_build("de_bar", fix$pro_dir, fix$ace_dir, c(up_fc = "2.5"))
stopifnot(
  metric_of(bar_strict, "acetyl_up_uncorrected") == 0L,
  metric_of(bar_strict, "acetyl_up") == 2L
)

# 3. Empty supplemental sheets (0 rows) work without error
root_empty <- tempfile("joint-supp-empty-")
fix_empty <- make_fixture(root_empty, include_supplemental = TRUE, empty_supplemental = TRUE)
bar_empty <- graph_joint_build("de_bar", fix_empty$pro_dir, fix_empty$ace_dir, character())
venn_empty <- graph_joint_build("de_venn", fix_empty$pro_dir, fix_empty$ace_dir, character())
stopifnot(
  metric_of(bar_empty, "protein_up") == 1L,
  metric_of(bar_empty, "protein_down") == 2L,
  metric_of(bar_empty, "acetyl_up") == 1L,
  metric_of(bar_empty, "acetyl_down") == 1L,
  metric_of(venn_empty, "shared_up") == 1L
)

# 4. Legacy workbooks without supplemental sheets stay single-layer with "Acetylomics (corrected)"
root_legacy <- tempfile("joint-legacy-")
fix_legacy <- make_fixture(root_legacy, include_supplemental = FALSE)
bar_legacy <- graph_joint_build("de_bar", fix_legacy$pro_dir, fix_legacy$ace_dir, character())
venn_legacy <- graph_joint_build("de_venn", fix_legacy$pro_dir, fix_legacy$ace_dir, character())
stopifnot(
  nrow(bar_legacy$data) == 4L,
  "Acetylomics (corrected)" %in% bar_legacy$data$omics,
  metric_of(bar_legacy, "protein_up") == 1L,
  metric_of(bar_legacy, "acetyl_up") == 1L,
  metric_of(venn_legacy, "shared_up") == 1L,
  !("shared_up_conventional_only" %in% venn_legacy$summary$metric)
)

# Verify ggplot builds cleanly for all variants
for (p in list(bar$plot, venn$plot, bar_empty$plot, bar_legacy$plot)) {
  built <- ggplot2::ggplot_build(p)
  stopifnot(length(built$data) >= 1L)
}

cat("All joint de_bar/de_venn supplemental & legacy tests passed\n")
