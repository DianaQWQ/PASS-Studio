protein_workbook_sheets <- function(sheets) {
  # Keep the existing workbook-wide N/A rule; only missing GeneID is blank.
  lapply(sheets, function(data) {
    if (!"NCBI GeneID" %in% names(data)) return(data)
    writexl::xl_sheet(data, cols = writexl::xl_col_spec("NCBI GeneID", na = ""))
  })
}

read_analysis_config <- function(path) {
  keys <- c("case_group", "control_group", "min_nonzero_per_group",
            "up_fc", "down_fc", "p_threshold", "round_digits")
  values <- read_key_value_config(path, keys)
  if (!nzchar(values[["case_group"]]) || !nzchar(values[["control_group"]]) ||
      values[["case_group"]] == values[["control_group"]]) {
    stop("case_group and control_group must be distinct and nonempty")
  }
  min_n <- config_number(values, "min_nonzero_per_group", lower = 2,
                         inclusive_lower = TRUE)
  digits <- config_number(values, "round_digits", lower = 0, upper = 12,
                          inclusive_lower = TRUE)
  if (min_n != as.integer(min_n) || digits != as.integer(digits)) {
    stop("min_nonzero_per_group and round_digits must be integers")
  }
  up <- config_number(values, "up_fc", lower = 1)
  down <- config_number(values, "down_fc", lower = 0, upper = 1)
  p <- config_number(values, "p_threshold", lower = 0, upper = 1,
                     inclusive_upper = FALSE)
  list(case_group = values[["case_group"]],
       control_group = values[["control_group"]],
       min_nonzero_per_group = as.integer(min_n),
       up_fc = up, down_fc = down, p_threshold = p,
       round_digits = as.integer(digits))
}

read_sample_design <- function(path, analysis) {
  if (!file.exists(path)) stop("Sample design not found: ", path)
  design <- utils::read.csv(path, check.names = FALSE, stringsAsFactors = FALSE,
                            fileEncoding = "UTF-8-BOM", na.strings = character())
  if (!identical(names(design), c("column", "group"))) {
    stop("Sample design must have column,group columns")
  }
  if (nrow(design) < 4L || any(!nzchar(design$column)) ||
      any(!nzchar(design$group)) || anyDuplicated(design$column)) {
    stop("Sample design needs unique, nonempty sample columns")
  }
  expected_groups <- c(analysis$case_group, analysis$control_group)
  if (!setequal(unique(design$group), expected_groups)) {
    stop("Sample design must contain only case_group and control_group")
  }
  counts <- table(factor(design$group, levels = expected_groups))
  if (any(counts < analysis$min_nonzero_per_group)) {
    stop("Each group needs at least min_nonzero_per_group samples")
  }
  design
}

read_protein_input <- function(path, design) {
  if (!file.exists(path)) stop("Input not found: ", path)
  if (!grepl("\\.xlsx$", path, ignore.case = TRUE)) {
    stop("First version accepts .xlsx input only")
  }
  if (!requireNamespace("readxl", quietly = TRUE)) stop("Install readxl")
  metadata <- c("Protein accession", "Protein description",
                "Gene name", "Unique peptides")
  # List cells preserve Excel's actual per-cell type; guessing a numeric column
  # can silently convert a late text cell to NA before validation sees it.
  header <- names(readxl::read_excel(path, sheet = 1, n_max = 0,
                                     .name_repair = "minimal"))
  has_geneid <- "NCBI GeneID" %in% header
  types <- c(rep("text", 3L), rep("list", 1L + nrow(design)),
             if (has_geneid) "text")
  raw <- as.data.frame(readxl::read_excel(path, sheet = 1,
                                           col_types = types,
                                           .name_repair = "minimal"),
                       check.names = FALSE, stringsAsFactors = FALSE)
  if (!nrow(raw) || anyDuplicated(names(raw))) {
    stop("Input needs data rows and unique column names")
  }
  expected <- c(metadata, design$column, if (has_geneid) "NCBI GeneID")
  if (!identical(names(raw), expected)) {
    stop("Input columns must match the four metadata columns followed by sample design order")
  }
  if (has_geneid) raw[["NCBI GeneID"]][is.na(raw[["NCBI GeneID"]])] <- ""
  if (any(is.na(raw[[metadata[1L]]]) |
          !nzchar(trimws(as.character(raw[[metadata[1L]]])))) ||
      anyDuplicated(raw[[metadata[1L]]])) {
    stop("Protein accession must be nonempty and unique")
  }
  parse_numeric_cell <- function(cell, column, index) {
    row <- index + 1L
    if (length(cell) != 1L) stop("Invalid cell in ", column, " at Excel row ", row)
    if (is.na(cell)) return(NA_real_)
    if (is.numeric(cell) && !inherits(cell, c("Date", "POSIXt"))) {
      number <- as.numeric(cell)
    } else if (is.character(cell)) {
      value <- trimws(cell)
      if (!nzchar(value) || toupper(value) == "NA") return(NA_real_)
      number <- suppressWarnings(as.numeric(value))
      if (is.na(number)) stop("Nonnumeric cell in ", column, " at Excel row ", row)
    } else {
      stop("Nonnumeric cell in ", column, " at Excel row ", row)
    }
    if (!is.finite(number) || number < 0) {
      stop("Intensity/peptide count must be finite and nonnegative in ",
           column, " at Excel row ", row)
    }
    number
  }
  missing_count <- 0L
  for (column in c(metadata[[4L]], design$column)) {
    cells <- raw[[column]]
    value <- vapply(seq_along(cells), function(index) {
      parse_numeric_cell(cells[[index]], column, index)
    }, numeric(1))
    if (column %in% design$column) {
      missing_count <- missing_count + sum(is.na(value))
    }
    raw[[column]] <- value
  }
  attr(raw, "missing_intensity_count") <- missing_count
  raw
}

protein_pvalue <- function(case, control) {
  a <- case[case > 0]
  b <- control[control > 0]
  if (length(a) < 2L || length(b) < 2L) return(NA_real_)
  tryCatch(stats::t.test(log2(a), log2(b), var.equal = TRUE)$p.value,
           error = function(e) NA_real_)
}

process_proteomics <- function(raw, design, analysis) {
  message("PROMS_PROGRESS|R/proteomics.R|\u8bfb\u53d6\u6837\u672c\u5f3a\u5ea6\u77e9\u9635")
  samples <- design$column
  matrix <- as.matrix(raw[, samples, drop = FALSE])
  storage.mode(matrix) <- "double"
  matrix[is.na(matrix)] <- 0
  case_idx <- which(design$group == analysis$case_group)
  control_idx <- which(design$group == analysis$control_group)

  center_row <- function(values) {
    nonzero <- values[values != 0]
    if (!length(nonzero)) return(rep(0, length(values)))
    ifelse(values != 0, values / mean(nonzero), 0)
  }
  message("PROMS_PROGRESS|R/proteomics.R|\u9010\u884c\u4e2d\u5fc3\u5316\u5f3a\u5ea6")
  centered <- t(apply(matrix, 1L, center_row))
  display_samples <- sub("^LFQ intensity[[:space:]]+", "", samples, ignore.case = TRUE)
  colnames(centered) <- paste0("Normalized ", display_samples)

  fc <- apply(centered, 1L, function(values) {
    a <- values[case_idx]
    b <- values[control_idx]
    a <- a[a != 0]
    b <- b[b != 0]
    if (!length(b)) return(NA_real_)
    if (!length(a)) return(0)
    mean(a) / mean(b)
  })
  message("PROMS_PROGRESS|R/proteomics.R|\u8ba1\u7b97 FC \u548c\u9010\u884c t \u68c0\u9a8c")
  pvalue <- apply(matrix, 1L, function(values) {
    protein_pvalue(values[case_idx], values[control_idx])
  })

  fc <- round(fc, analysis$round_digits)
  centered <- round(centered, analysis$round_digits)
  fc_column <- sprintf("FC (%s/%s)", analysis$case_group, analysis$control_group)
  processed <- cbind(raw, as.data.frame(centered, check.names = FALSE))
  processed[[fc_column]] <- fc
  processed[["P-value"]] <- pvalue

  case_nonzero <- rowSums(matrix[, case_idx, drop = FALSE] > 0)
  control_nonzero <- rowSums(matrix[, control_idx, drop = FALSE] > 0)
  keep <- case_nonzero >= analysis$min_nonzero_per_group &
          control_nonzero >= analysis$min_nonzero_per_group
  up <- keep & !is.na(fc) & !is.na(pvalue) &
        fc >= analysis$up_fc & pvalue < analysis$p_threshold
  down <- keep & !is.na(fc) & !is.na(pvalue) &
          fc > 0 & fc <= analysis$down_fc & pvalue < analysis$p_threshold
  if (any(up & down)) stop("Invalid overlapping FC thresholds")

  case_specific <- case_nonzero >= 2L & control_nonzero == 0L
  control_specific <- control_nonzero >= 2L & case_nonzero == 0L
  ordered_samples <- c(case_idx, control_idx)
  metadata <- c("Protein accession", "Gene name", "Protein description", "Unique peptides")
  if ("NCBI GeneID" %in% names(raw)) metadata <- c(metadata, "NCBI GeneID")
  review_columns <- c(match(metadata, names(raw)),
                      match(samples[ordered_samples], names(raw)),
                      ncol(raw) + ordered_samples)
  review <- processed[, review_columns, drop = FALSE]

  all_zero <- rowSums(matrix != 0) == 0
  any_zero <- rowSums(matrix == 0) > 0
  summary <- data.frame(
    metric = c("input_rows", "all_zero_rows", "partial_zero_rows",
               "no_zero_rows", "missing_intensity_cells",
               "pvalue_available", "pvalue_unavailable",
               "fc_unavailable", "fc_zero", "kept_rows",
               "removed_rows", "up_rows", "down_rows"),
    value = c(nrow(raw), sum(all_zero), sum(any_zero & !all_zero),
              sum(!any_zero), attr(raw, "missing_intensity_count"),
              sum(!is.na(pvalue)), sum(is.na(pvalue)),
              sum(is.na(fc)), sum(!is.na(fc) & fc == 0),
              sum(keep), sum(!keep), sum(up), sum(down))
  )
  list(processed = processed, all = processed[keep, , drop = FALSE],
       up = processed[up, , drop = FALSE],
       down = processed[down, , drop = FALSE],
       case_specific = review[case_specific, , drop = FALSE],
       control_specific = review[control_specific, , drop = FALSE],
       specific_two = c(case = sum(case_specific & case_nonzero == 2L),
                        control = sum(control_specific & control_nonzero == 2L)),
       keep = keep, up_index = up, down_index = down,
       summary = summary, fc_column = fc_column)
}
