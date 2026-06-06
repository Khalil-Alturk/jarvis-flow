import time
import os
import comtypes.client

def main():
    print("This script will poll the focused element every 1.5 seconds for 15 seconds.")
    print("You can switch windows and click in different text editors (Notepad++, Notepad, etc.).")
    print("Starting in 3 seconds...")
    time.sleep(3)

    try:
        tlb_path = os.path.join(os.environ.get("SystemRoot", "C:\\Windows"), "System32", "UIAutomationCore.dll")
        comtypes.client.GetModule(tlb_path)
        import comtypes.gen.UIAutomationClient as uia_client
    except Exception as e:
        print(f"Failed to load UIAutomationClient: {e}")
        return

    try:
        uia = comtypes.client.CreateObject(
            comtypes.GUID("{ff48dba4-60ef-4201-aa87-54103eef594e}"),
            interface=uia_client.IUIAutomation
        )
    except Exception as e:
        print(f"Error creating IUIAutomation: {e}")
        return

    start_time = time.time()
    last_el_desc = ""

    while time.time() - start_time < 15.0:
        try:
            element = uia.GetFocusedElement()
            if element:
                name = element.CurrentName
                class_name = element.CurrentClassName
                control_type = element.CurrentControlType
                
                desc = f"Name: '{name}' | Class: '{class_name}' | Type: {control_type}"
                if desc != last_el_desc:
                    print("\n" + "="*50)
                    print(desc)
                    last_el_desc = desc

                    # Check ValuePattern
                    try:
                        pattern = element.GetCurrentPattern(uia_client.UIA_ValuePatternId)
                        if pattern:
                            val_pattern = pattern.QueryInterface(uia_client.IUIAutomationValuePattern)
                            print(f"  ValuePattern:  Supported! Value='{val_pattern.CurrentValue}'")
                        else:
                            print("  ValuePattern:  Not supported")
                    except Exception as e:
                        print(f"  ValuePattern:  Error checking: {e}")

                    # Check TextPattern
                    try:
                        pattern = element.GetCurrentPattern(uia_client.UIA_TextPatternId)
                        if pattern:
                            text_pattern = pattern.QueryInterface(uia_client.IUIAutomationTextPattern)
                            document_range = text_pattern.DocumentRange
                            # Print first 100 chars of text
                            txt = document_range.GetText(-1)
                            print(f"  TextPattern:   Supported! Text='{txt[:100]}...'")
                        else:
                            print("  TextPattern:   Not supported")
                    except Exception as e:
                        print(f"  TextPattern:   Error checking: {e}")

                    # Check LegacyIAccessiblePattern
                    try:
                        pattern = element.GetCurrentPattern(uia_client.UIA_LegacyIAccessiblePatternId)
                        if pattern:
                            legacy = pattern.QueryInterface(uia_client.IUIAutomationLegacyIAccessiblePattern)
                            print(f"  LegacyIAccessible: Supported! Value='{legacy.CurrentValue}', Name='{legacy.CurrentName}'")
                        else:
                            print("  LegacyIAccessible: Not supported")
                    except Exception as e:
                        print(f"  LegacyIAccessible: Error checking: {e}")
            else:
                print("GetFocusedElement returned None")
        except Exception as e:
            print(f"Error checking element: {e}")
        
        time.sleep(1.5)

if __name__ == "__main__":
    main()
