parse_module_args <- function(args, required, allowed, usage) {
  if (length(args) == 1L && args[[1L]] == "--help") {
    cat(usage, "\n")
    quit(save = "no", status = 0L)
  }
  if (!length(args) || length(args) %% 2L != 0L) {
    cat(usage, "\n")
    stop("Arguments must be --name value pairs")
  }
  keys <- args[seq.int(1L, length(args), by = 2L)]
  if (any(!grepl("^--[a-z-]+$", keys))) stop("Invalid option name")
  keys <- sub("^--", "", keys)
  if (anyDuplicated(keys) || any(!keys %in% allowed)) {
    stop("Unknown or repeated option")
  }
  options <- stats::setNames(args[seq.int(2L, length(args), by = 2L)], keys)
  missing <- setdiff(required, names(options))
  if (length(missing) || any(!nzchar(options))) {
    stop("Required options missing or empty: ", paste(required, collapse = ", "))
  }
  options
}

choose_module_run_dir <- function(root, prefix) {
  if (!dir.exists(root) && !dir.create(root, recursive = TRUE)) {
    stop("Cannot create runs directory: ", root)
  }
  root <- normalizePath(root, winslash = "/", mustWork = TRUE)
  stamp <- format(Sys.time(), "%Y%m%d-%H%M%S")
  for (attempt in seq_len(100L)) {
    name <- sprintf("%s-%s-%d-%03d", prefix, stamp, Sys.getpid(), attempt)
    path <- file.path(root, name)
    if (dir.create(path, showWarnings = FALSE)) {
      return(normalizePath(path, winslash = "/", mustWork = TRUE))
    }
  }
  stop("Cannot create a unique run directory")
}

copy_module_config <- function(path, run_dir, name, expected_md5) {
  destination <- file.path(run_dir, name)
  if (!file.copy(path, destination, overwrite = FALSE)) {
    stop("Cannot record config file: ", path)
  }
  if (!identical(unname(tools::md5sum(destination)), unname(expected_md5))) {
    stop("Copied config differs from source: ", path)
  }
}

module_package_version <- function(name) {
  version <- utils::packageDescription(name)$Version
  if (is.null(version)) return("unknown")
  as.character(version)
}

assert_module_hashes <- function(paths, hashes, context) {
  now <- unname(tools::md5sum(paths))
  if (!identical(now, unname(hashes))) {
    stop(context, " changed during processing; run is incomplete")
  }
}

write_module_manifest <- function(run_dir, keys, values) {
  if (length(keys) != length(values) || anyDuplicated(keys)) {
    stop("Invalid manifest entries")
  }
  manifest <- data.frame(key = keys, value = as.character(values),
                         stringsAsFactors = FALSE)
  destination <- file.path(run_dir, "run_info.tsv")
  if (file.exists(destination)) stop("Refusing to overwrite manifest")
  utils::write.table(manifest, destination, sep = "\t", quote = TRUE,
                     row.names = FALSE, fileEncoding = "UTF-8")
}

read_preprocess_run <- function(run_dir) {
  run_dir <- normalizePath(run_dir, winslash = "/", mustWork = TRUE)
  if (!dir.exists(run_dir)) stop("Preprocess result is not a directory")
  manifest_path <- file.path(run_dir, "run_info.tsv")
  if (!file.exists(manifest_path)) stop("Preprocess result has no run_info.tsv")
  manifest <- utils::read.delim(manifest_path, check.names = FALSE,
                                stringsAsFactors = FALSE,
                                fileEncoding = "UTF-8-BOM",
                                na.strings = character())
  if (!identical(names(manifest), c("key", "value")) ||
      anyDuplicated(manifest$key) || any(!nzchar(manifest$key))) {
    stop("Invalid preprocess manifest")
  }
  values <- stats::setNames(manifest$value, manifest$key)
  required <- c("status", "module", "volcano_input_md5",
                "analysis_copy_md5", "pro_centered_md5", "pro_DE_md5")
  if (length(setdiff(required, names(values))) ||
      !identical(values[["status"]], "complete") ||
      !identical(values[["module"]], "preprocess")) {
    stop("Selected directory is not a completed preprocess run")
  }
  files <- c(volcano_input = "volcano_input.csv",
             analysis_copy = "analysis.csv",
             pro_centered = "pro_centered.xlsx",
             pro_DE = "pro_DE.xlsx")
  paths <- file.path(run_dir, unname(files))
  if (any(!file.exists(paths))) stop("Preprocess result is missing required files")
  expected <- unname(vapply(names(files), function(name) {
    values[[paste0(name, "_md5")]]
  }, character(1)))
  if (any(!grepl("^[0-9a-fA-F]{32}$", expected))) {
    stop("Invalid preprocess file hashes in manifest")
  }
  actual <- unname(tools::md5sum(paths))
  if (!identical(tolower(actual), tolower(expected))) {
    stop("Preprocess result file hash mismatch")
  }

  data <- utils::read.csv(paths[[1L]], check.names = FALSE,
                          stringsAsFactors = FALSE,
                          fileEncoding = "UTF-8-BOM", na.strings = "N/A",
                          colClasses = c("integer", "character", "character",
                                         "numeric", "numeric"))
  expected_columns <- c("input_excel_row", "protein_accession", "gene",
                        "fc", "p_value")
  if (!identical(names(data), expected_columns) ||
      !nrow(data) ||
      anyNA(data$input_excel_row) ||
      any(data$input_excel_row < 2L) ||
      anyDuplicated(data$input_excel_row) ||
      anyNA(data$protein_accession) ||
      any(!nzchar(trimws(data$protein_accession))) ||
      anyDuplicated(data$protein_accession) ||
      anyNA(data$gene) || any(!nzchar(trimws(data$gene))) ||
      any(!is.na(data$fc) & !is.finite(data$fc)) ||
      any(!is.na(data$p_value) & (!is.finite(data$p_value) |
                                    data$p_value < 0 | data$p_value > 1))) {
    stop("Invalid volcano_input.csv in preprocess result")
  }
  list(dir = run_dir, data = data, analysis_path = paths[[2L]],
       tracked_files = c(manifest_path, paths),
       tracked_hashes = unname(tools::md5sum(c(manifest_path, paths))),
       hashes = actual)
}
