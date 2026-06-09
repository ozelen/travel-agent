import { Box, Stack, Typography } from "@mui/material";
import ExploreIcon from "@mui/icons-material/Explore";
import { t } from "../i18n";

export function EmptyState() {
  return (
    <Box
      role="status"
      sx={{
        flex: 1,
        display: "flex",
        flexDirection: "column",
        justifyContent: "center",
        alignItems: "center",
        textAlign: "center",
        px: 3,
        py: 4,
      }}
    >
      <Stack spacing={1.5} sx={{ alignItems: "center", maxWidth: 420 }}>
        <ExploreIcon sx={{ fontSize: 48 }} color="primary" />
        <Typography variant="h6" component="h2" sx={{ fontWeight: 600 }}>
          {t("empty_title")}
        </Typography>
        <Typography variant="body2" color="text.secondary">
          {t("empty_subtitle")}
        </Typography>
      </Stack>
    </Box>
  );
}
