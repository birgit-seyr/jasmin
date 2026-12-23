import {
  AbsencesIcon,
  CategoriesIcon,
  EmployeesIcon,
  SaturdayShiftsIcon,
  WeeklyStaffPlanIcon,
} from "@shared/icons";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import SidebarShell from "./SidebarShell";

interface StaffSidebarProps {
  openKeys?: string[];
  onOpenChange?: (keys: string[]) => void;
}

export default function StaffSidebar({
  openKeys,
  onOpenChange,
}: StaffSidebarProps) {
  const { t } = useTranslation();

  const items = [
    {
      key: "staff-weekly-plan",
      icon: <WeeklyStaffPlanIcon />,
      label: (
        <Link to="/staff/weekly-staff-plan">
          {t("staff.weekly_staff_plan")}
        </Link>
      ),
    },
    {
      key: "staff-absences",
      icon: <AbsencesIcon />,
      label: <Link to="/staff/absences">{t("staff.absences")}</Link>,
    },
    {
      key: "staff-saturday-shifts",
      icon: <SaturdayShiftsIcon />,
      label: (
        <Link to="/staff/saturday-shifts">{t("staff.saturday_shifts")}</Link>
      ),
    },

    {
      key: "staff-employees",
      icon: <EmployeesIcon />,
      label: <Link to="/staff/employees">{t("staff.employees")}</Link>,
    },
    {
      key: "staff-weekly-plan-categories",
      icon: <CategoriesIcon />,

      label: (
        <Link to="/staff/weekly-plan-categories">
          {t("staff.weekly_plan_categories")}
        </Link>
      ),
    },
  ];

  return (
    <SidebarShell
      header={t("nav.staff")}
      items={items}
      openKeys={openKeys}
      onOpenChange={onOpenChange}
    />
  );
}
